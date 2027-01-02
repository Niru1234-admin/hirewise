"""Bounded, process-local jobs for shared interview materials."""

from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
from time import monotonic
from uuid import UUID

from anyio import create_task_group
from anyio.abc import TaskGroup

from interview_materials_models import GenerationJob, GenerationProblem

logger = logging.getLogger(__name__)
STATUS_TTL_SECONDS = 15 * 60
MAX_REMEMBERED_JOBS = 64
JobScope = tuple[UUID, UUID, int, int]
JobKey = tuple[JobScope, UUID]


class GenerationFailure(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.problem = GenerationProblem(code=code, message=message)


@dataclass
class JobEntry:
    revision: int
    status: GenerationJob
    finished_at: float | None = None


class GenerationJobs:
    """Only the application's event loop accesses this registry."""

    def __init__(self, tasks: TaskGroup):
        self.tasks = tasks
        self.entries: dict[JobKey, JobEntry] = {}
        self.active: JobKey | None = None

    def prune(self):
        cutoff = monotonic() - STATUS_TTL_SECONDS
        for key, entry in list(self.entries.items()):
            if entry.finished_at is not None and entry.finished_at <= cutoff:
                del self.entries[key]

    def existing(self, scope: JobScope, job_id: UUID, revision: int) -> GenerationJob | None:
        self.prune()
        entry = self.entries.get((scope, job_id))
        if entry is not None:
            if entry.revision != revision:
                raise GenerationFailure("job_id_conflict", "Use a new generation request after reloading the draft.")
            return entry.status
        if any(key[0][1:] == scope[1:] and entry.revision == revision and entry.status.status == "succeeded"
               for key, entry in self.entries.items()):
            # The request's workspace read may have raced with this completed save.
            raise GenerationFailure("stale_draft", "The draft changed. Reload before continuing.")
        if self.active is not None:
            active = self.entries[self.active]
            if self.active[0] == scope and active.revision == revision:
                return active.status
            raise GenerationFailure("generation_busy", "Another draft is being generated. Try again shortly.")
        return None

    def start(self, scope: JobScope, job_id: UUID, revision: int, run: Callable[[], Awaitable[int]]) -> GenerationJob:
        if len(self.entries) >= MAX_REMEMBERED_JOBS:
            del self.entries[next(iter(self.entries))]
        key = (scope, job_id)
        status = GenerationJob(id=job_id, status="running")
        entry = JobEntry(revision=revision, status=status)
        self.entries[key] = entry
        self.active = key
        self.tasks.start_soon(self.execute, entry, run)
        return status

    def read(self, scope: JobScope, job_id: UUID) -> GenerationJob | None:
        self.prune()
        entry = self.entries.get((scope, job_id))
        return entry.status if entry is not None else None

    async def execute(self, entry: JobEntry, run: Callable[[], Awaitable[int]]):
        try:
            revision = await run()
            entry.status = GenerationJob(id=entry.status.id, status="succeeded", draft_revision=revision)
        except GenerationFailure as error:
            entry.status = GenerationJob(id=entry.status.id, status="failed", error=error.problem)
        except Exception as error:
            logger.error("Shared draft generation failed (%s)", type(error).__name__)
            entry.status = GenerationJob(id=entry.status.id, status="failed", error=GenerationProblem(
                code="generation_unavailable", message="Could not generate a draft. Try again or prepare it manually.",
            ))
        finally:
            entry.finished_at = monotonic()
            self.active = None


@asynccontextmanager
async def generation_lifespan(app):
    async with create_task_group() as tasks:
        app.state.interview_generation_jobs = GenerationJobs(tasks)
        try:
            yield
        finally:
            tasks.cancel_scope.cancel()
