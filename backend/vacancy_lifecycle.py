"""US-011: publish and close assigned vacancies without deleting history."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict

from account import Account
from staff import require_recruiter
from vacancy_management import (
    LOCK_SQL, PRIVATE_HEADERS, ManagedVacancy, VacancySnapshot,
    fail, from_row, vacancy_transaction,
)

router = APIRouter(prefix="/api/staff/recruiter/vacancy-management")

# Database time, evaluated after the existing US-010 row lock, is authoritative.
# Update only these lifecycle fields; keep the deadline, applications and criteria.
PUBLISH_SQL = """
    update hirewise.vacancies
    set status = 'published', ever_published = true
    where id = %s and status = 'draft' and closes_at > clock_timestamp()
    returning id, title, description, status::text, closes_at
"""

CLOSE_SQL = """
    update hirewise.vacancies
    set status = 'closed', ever_published = true
    where id = %s and status = 'published'
    returning id, title, description, status::text, closes_at
"""


class LifecycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected: VacancySnapshot


def transition(
    vacancy_id: UUID, request: LifecycleRequest, recruiter: Account,
    action: Literal["publish", "close"],
) -> ManagedVacancy:
    with vacancy_transaction() as connection:
        # Same lock as US-010 edit: serializes lifecycle, edits and compatible
        # application-submission locks, and rechecks role + assignment.
        row = connection.execute(LOCK_SQL, (recruiter.id, vacancy_id)).fetchone()
        if row is None:
            raise fail(404, "Vacancy not found.")

        current = from_row(row)
        required_status = "draft" if action == "publish" else "published"
        if current.status != required_status:
            raise fail(409, "Only drafts can be published. Reload vacancies." if action == "publish"
                       else "Only published vacancies can be closed. Reload vacancies.")

        expected = request.expected
        if (current.title, current.description, current.closes_at) != (
            expected.title, expected.description, expected.closes_at,
        ):
            raise fail(409, "This vacancy changed. Reload it before continuing.")

        if action == "publish":
            if not current.title.strip() or not current.description.strip():
                raise fail(422, "Enter a title and job description before publishing.")
            row = connection.execute(PUBLISH_SQL, (vacancy_id,)).fetchone()
            if row is None:
                raise fail(422, "Choose an application deadline in the future before publishing.")
        else:
            # Closing an expired published role is allowed. Never move its
            # original deadline or change application/criterion history.
            row = connection.execute(CLOSE_SQL, (vacancy_id,)).fetchone()
            if row is None:
                raise fail(409, "This vacancy is no longer published. Reload vacancies.")

        return from_row(row)


@router.post("/{vacancy_id}/publish", response_model=ManagedVacancy)
def publish_vacancy(
    vacancy_id: UUID, request: LifecycleRequest, response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> ManagedVacancy:
    response.headers.update(PRIVATE_HEADERS)
    return transition(vacancy_id, request, recruiter, "publish")


@router.post("/{vacancy_id}/close", response_model=ManagedVacancy)
def close_vacancy(
    vacancy_id: UUID, request: LifecycleRequest, response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> ManagedVacancy:
    response.headers.update(PRIVATE_HEADERS)
    return transition(vacancy_id, request, recruiter, "close")
