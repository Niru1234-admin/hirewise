"""Recruiter workflows for the shared questions and rubric of a saved round."""

from contextlib import contextmanager
import logging
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from account import Account
from cv_uploads import db_connection
from interview_ai import DraftUnavailable, generate_shared
from interview_materials_models import (
    SCALE, SCALE_ID, ApprovedMaterials, CopyMaterials, MaterialCopySource, MaterialsWorkspace,
    MaterialVersionSummary, RevisionRequest, SaveMaterials, SharedContent,
)
from staff import require_recruiter
from vacancy_criteria import PRIVATE_HEADERS, read_assigned_description

logger = logging.getLogger(__name__)
MATERIALS_PATH = "/api/staff/recruiter/vacancies/{vacancy_id}/interview-plans/{plan_version}/rounds/{round_number}/materials"
MAX_BODY = 96 * 1024


def fail(status, code, message):
    return HTTPException(status, {"code": code, "message": message})


class PrivatePreparationRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def private_handle(request: Request):
            received = 0

            async def receive():
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > MAX_BODY:
                    raise fail(413, "request_too_large", "The preparation request exceeds the size limit.")
                return message

            try:
                response = await handle(Request(request.scope, receive))
            except RequestValidationError:
                response = JSONResponse({
                    "code": "invalid_fields", "message": "Check the interview preparation fields and try again.",
                }, 422)
            except ResponseValidationError:
                logger.error("Interview preparation response validation failed for route=%s", self.path)
                response = JSONResponse({
                    "code": "preparation_unavailable", "message": "Interview preparation is temporarily unavailable.",
                }, 503)
            except HTTPException as error:
                content = error.detail if isinstance(error.detail, dict) else {
                    "code": {401: "sign_in_required", 403: "access_denied", 404: "not_found"}.get(
                        error.status_code, "request_failed"
                    ),
                    "message": error.detail,
                }
                response = JSONResponse(content, error.status_code, headers=error.headers)
            response.headers.update(PRIVATE_HEADERS)
            return response

        return private_handle


router = APIRouter(route_class=PrivatePreparationRoute, tags=["interview-materials"])


@contextmanager
def preparation_transaction():
    try:
        with db_connection() as connection, connection.transaction():
            connection.execute("set local lock_timeout = '5s'")
            connection.execute("set local statement_timeout = '10s'")
            yield connection
    except (psycopg.Error, KeyError) as error:
        if isinstance(error, psycopg.errors.CheckViolation) and error.diag.constraint_name == "interview_release_state":
            raise fail(409, "preparation_closed", "Preparation is closed for this booking.") from None
        logger.warning("Interview preparation transaction failed (%s)", type(error).__name__)
        raise fail(503, "preparation_unavailable", "Interview preparation is temporarily unavailable.") from None


def one(connection, sql, values):
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(sql, values).fetchone()


def rows(connection, sql, values):
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(sql, values).fetchall()


def draft_changed():
    return fail(409, "stale_draft", "The draft changed. Reload before continuing.")


def generation_failed():
    return fail(503, "generation_unavailable", "Could not generate a draft. Try again or prepare it manually.")


def round_context(connection, recruiter_id, vacancy_id, plan_version, round_number, *, write=False):
    description = read_assigned_description(connection, recruiter_id, vacancy_id, lock_for_approval=write)
    saved_round = one(connection, """
        select p.id as plan_version_id, r.round_number, r.title, r.kind
        from hirewise.vacancy_interview_plan_versions p
        join hirewise.vacancy_interview_rounds r on r.plan_version_id = p.id
        where p.vacancy_id = %s and p.version = %s and r.round_number = %s
    """, (vacancy_id, plan_version, round_number))
    if saved_round is None:
        raise fail(404, "not_found", "Interview round not found.")
    return saved_round, description


def round_scope(saved_round):
    return saved_round["plan_version_id"], saved_round["round_number"]


DRAFT_SQL = """
    select revision, questions, criteria, source, model, updated_by, updated_at, copied_from_materials_version_id
    from hirewise.interview_material_drafts where plan_version_id = %s and round_number = %s
"""
VERSIONS_SQL = """
    select m.id, m.plan_version_id, m.round_number, m.version, m.draft_revision,
           m.questions, m.source, m.model, m.approved_by, m.approved_at, m.copied_from_materials_version_id,
           r.id as rubric_version_id, r.version as rubric_version, r.criteria,
           r.compatibility_group_id, r.previous_rubric_version_id, r.compatibility_reason
    from hirewise.interview_material_versions m
    join hirewise.interview_rubric_versions r on r.id = m.rubric_version_id
    where m.plan_version_id = %s and m.round_number = %s
"""
SAVE_SQL = """
    insert into hirewise.interview_material_drafts
        (plan_version_id, round_number, revision, questions, criteria, source, model, updated_by,
         copied_from_materials_version_id)
    values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    on conflict (plan_version_id, round_number) do update set
        revision = excluded.revision, questions = excluded.questions, criteria = excluded.criteria,
        source = excluded.source, model = excluded.model, updated_by = excluded.updated_by,
        copied_from_materials_version_id = excluded.copied_from_materials_version_id,
        updated_at = clock_timestamp()
"""


def approved_material(connection, scope, version_id):
    approval = one(connection, VERSIONS_SQL + " and m.id = %s", (*scope, version_id))
    if approval is None:
        raise fail(404, "not_found", "Approved interview materials not found.")
    return {**approval, "scale": SCALE}


def material_workspace(connection, saved_round):
    scope = round_scope(saved_round)
    draft = one(connection, DRAFT_SQL, scope)
    latest = one(connection, VERSIONS_SQL + " order by m.version desc limit 1", scope)
    status = "not_started"
    if latest:
        status = "approved" if draft["revision"] == latest["draft_revision"] else "needs_approval"
    elif draft:
        status = "draft"
    return {
        "round": saved_round, "scale": SCALE, "status": status, "draft": draft,
        "latest_approval": {**latest, "scale": SCALE} if latest else None,
    }


def require_revision(draft, expected_revision):
    if (draft["revision"] if draft else 0) != expected_revision:
        raise draft_changed()


def save_draft(connection, scope, content, draft, recruiter_id, source, model, copied_from=None):
    data = content.model_dump(mode="json", include={"questions", "criteria"})
    fields = {**data, "source": source, "model": model, "copied_from_materials_version_id": copied_from}
    if draft and all(draft[key] == value for key, value in fields.items()):
        return
    revision = draft["revision"] + 1 if draft else 1
    connection.execute(SAVE_SQL, (
        *scope, revision, Jsonb(data["questions"]), Jsonb(data["criteria"]), source, model, recruiter_id, copied_from,
    ))


@router.get(MATERIALS_PATH, response_model=MaterialsWorkspace)
def read_materials(vacancy_id: UUID, plan_version: int, round_number: int,
                   recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        saved_round, _ = round_context(connection, recruiter.id, vacancy_id, plan_version, round_number)
        return material_workspace(connection, saved_round)


@router.put(MATERIALS_PATH + "/draft", response_model=MaterialsWorkspace)
def edit_materials(vacancy_id: UUID, plan_version: int, round_number: int, edit: SaveMaterials,
                   recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        saved_round, _ = round_context(connection, recruiter.id, vacancy_id, plan_version, round_number, write=True)
        scope = round_scope(saved_round)
        draft = one(connection, DRAFT_SQL, scope)
        require_revision(draft, edit.expected_revision)
        source, model = (draft["source"], draft["model"]) if draft else ("manual", None)
        save_draft(connection, scope, edit, draft, recruiter.id, source, model,
                   draft["copied_from_materials_version_id"] if draft else None)
        return material_workspace(connection, saved_round)


@router.get(MATERIALS_PATH + "/copy-sources", response_model=list[MaterialCopySource])
def material_copy_sources(vacancy_id: UUID, plan_version: int, round_number: int,
                          recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        saved_round, _ = round_context(connection, recruiter.id, vacancy_id, plan_version, round_number)
        return rows(connection, """
            select distinct on (p.version, m.round_number) m.id, m.version, p.version as plan_version,
                   m.round_number, r.title
            from hirewise.interview_material_versions m
            join hirewise.vacancy_interview_plan_versions p on p.id = m.plan_version_id
            join hirewise.vacancy_interview_rounds r
                on r.plan_version_id = m.plan_version_id and r.round_number = m.round_number
            where p.vacancy_id = %s and (m.plan_version_id, m.round_number) <> (%s, %s)
            order by p.version desc, m.round_number, m.version desc
            limit 50
        """, (vacancy_id, *round_scope(saved_round)))


@router.post(MATERIALS_PATH + "/copy", response_model=MaterialsWorkspace)
def copy_materials(vacancy_id: UUID, plan_version: int, round_number: int, request: CopyMaterials,
                   recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        saved_round, _ = round_context(connection, recruiter.id, vacancy_id, plan_version, round_number, write=True)
        scope = round_scope(saved_round)
        draft = one(connection, DRAFT_SQL, scope)
        require_revision(draft, request.expected_revision)
        source_scope = connection.execute("""
            select m.plan_version_id, m.round_number
            from hirewise.interview_material_versions m
            join hirewise.vacancy_interview_plan_versions p on p.id = m.plan_version_id
            where m.id = %s and p.vacancy_id = %s and (m.plan_version_id, m.round_number) <> (%s, %s)
        """, (request.source_materials_version_id, vacancy_id, *scope)).fetchone()
        if source_scope is None:
            raise fail(404, "not_found", "Approved source materials not found.")
        source = approved_material(connection, source_scope, request.source_materials_version_id)
        content = SharedContent(questions=source["questions"], criteria=source["criteria"])
        save_draft(connection, scope, content, draft, recruiter.id, source["source"], source["model"], source["id"])
        return material_workspace(connection, saved_round)


@router.post(MATERIALS_PATH + "/generate", response_model=MaterialsWorkspace)
def generate_materials(vacancy_id: UUID, plan_version: int, round_number: int, request: RevisionRequest,
                       recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        saved_round, description = round_context(connection, recruiter.id, vacancy_id, plan_version, round_number)
        require_revision(one(connection, DRAFT_SQL, round_scope(saved_round)), request.expected_revision)
    if not description.strip() or len(description) > 12_000:
        raise fail(422, "invalid_description", "A vacancy description of up to 12,000 characters is required.")
    try:
        content, model = generate_shared(description, saved_round["title"], saved_round["kind"])
    except DraftUnavailable:
        raise generation_failed() from None
    with preparation_transaction() as connection:
        current_round, current_description = round_context(
            connection, recruiter.id, vacancy_id, plan_version, round_number, write=True,
        )
        scope = round_scope(current_round)
        draft = one(connection, DRAFT_SQL, scope)
        require_revision(draft, request.expected_revision)
        if current_description != description or current_round != saved_round:
            raise draft_changed()
        save_draft(connection, scope, content, draft, recruiter.id, "ollama", model)
        return material_workspace(connection, current_round)


@router.post(MATERIALS_PATH + "/approve", response_model=ApprovedMaterials)
def approve_materials(vacancy_id: UUID, plan_version: int, round_number: int, request: RevisionRequest,
                      recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        saved_round, _ = round_context(connection, recruiter.id, vacancy_id, plan_version, round_number, write=True)
        scope = round_scope(saved_round)
        workspace = material_workspace(connection, saved_round)
        draft, latest = workspace["draft"], workspace["latest_approval"]
        require_revision(draft, request.expected_revision)
        if not draft:
            raise fail(409, "draft_required", "Save a draft before approving materials.")
        if workspace["status"] == "approved":
            return latest

        if latest and latest["criteria"] == draft["criteria"]:
            rubric_id = latest["rubric_version_id"]
        else:
            (rubric_id,) = connection.execute("""
                insert into hirewise.interview_rubric_versions
                    (plan_version_id, round_number, version, previous_rubric_version_id,
                     compatibility_reason, criteria, scale_id, approved_by)
                values (%s, %s, %s, %s, %s, %s, %s, %s) returning id
            """, (
                *scope, latest["rubric_version"] + 1 if latest else 1,
                latest["rubric_version_id"] if latest else None, "criteria_changed" if latest else "initial",
                Jsonb(draft["criteria"]), SCALE_ID, recruiter.id,
            )).fetchone()
        (version_id,) = connection.execute("""
            insert into hirewise.interview_material_versions
                (plan_version_id, round_number, version, draft_revision, rubric_version_id,
                 questions, source, model, copied_from_materials_version_id, approved_by)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id
        """, (
            *scope, latest["version"] + 1 if latest else 1, draft["revision"], rubric_id,
            Jsonb(draft["questions"]), draft["source"], draft["model"],
            draft["copied_from_materials_version_id"], recruiter.id,
        )).fetchone()
        return approved_material(connection, scope, version_id)


@router.get(MATERIALS_PATH + "/versions", response_model=list[MaterialVersionSummary])
def material_history(vacancy_id: UUID, plan_version: int, round_number: int,
                     recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        saved_round, _ = round_context(connection, recruiter.id, vacancy_id, plan_version, round_number)
        return rows(connection, """
            select m.id, m.version, m.draft_revision, m.approved_at, m.approved_by,
                   r.id as rubric_version_id, r.version as rubric_version, r.compatibility_group_id,
                   r.previous_rubric_version_id, r.compatibility_reason
            from hirewise.interview_material_versions m
            join hirewise.interview_rubric_versions r on r.id = m.rubric_version_id
            where m.plan_version_id = %s and m.round_number = %s order by m.version desc
        """, round_scope(saved_round))


@router.get(MATERIALS_PATH + "/versions/{version_id}", response_model=ApprovedMaterials)
def material_version(vacancy_id: UUID, plan_version: int, round_number: int, version_id: UUID,
                     recruiter: Account = Depends(require_recruiter)):
    with preparation_transaction() as connection:
        saved_round, _ = round_context(connection, recruiter.id, vacancy_id, plan_version, round_number)
        return approved_material(connection, round_scope(saved_round), version_id)
