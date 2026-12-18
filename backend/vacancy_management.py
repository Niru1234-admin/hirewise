"""US-010: recruiter-scoped creation and editing of draft vacancies."""

import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from account import Account
from cv_uploads import db_connection
from staff import require_recruiter

router = APIRouter(prefix="/api/staff/recruiter/vacancy-management")
logger = logging.getLogger(__name__)
PRIVATE_HEADERS = {"Cache-Control": "private, no-store"}

ROLE_LOCK_SQL = """
    select 1 from hirewise.staff_roles
    where user_id = %s and role = 'recruiter'
    for share
"""

LIST_SQL = """
    select v.id, v.title, v.description, v.status::text, v.closes_at
    from hirewise.recruiter_vacancy_assignments as a
    join hirewise.staff_roles as s
      on s.user_id = a.recruiter_id and s.role = 'recruiter'
    join hirewise.vacancies as v on v.id = a.vacancy_id
    where a.recruiter_id = %s
    order by v.title, v.id
"""

INSERT_SQL = """
    insert into hirewise.vacancies (title, description, status, closes_at)
    values (%s, %s, 'draft', %s)
    returning id, title, description, status::text, closes_at
"""

ASSIGN_SQL = """
    insert into hirewise.recruiter_vacancy_assignments (recruiter_id, vacancy_id)
    values (%s, %s)
"""

LOCK_SQL = """
    select v.id, v.title, v.description, v.status::text, v.closes_at
    from hirewise.recruiter_vacancy_assignments as a
    join hirewise.staff_roles as s
      on s.user_id = a.recruiter_id and s.role = 'recruiter'
    join hirewise.vacancies as v on v.id = a.vacancy_id
    where a.recruiter_id = %s and a.vacancy_id = %s
    for no key update of v for share of a, s
"""

UPDATE_SQL = """
    update hirewise.vacancies
    set title = %s, description = %s, closes_at = %s
    where id = %s and status = 'draft'
    returning id, title, description, status::text, closes_at
"""


class VacancyFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12_000)]
    closes_at: AwareDatetime


class VacancySnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    description: str
    closes_at: AwareDatetime


class VacancyEdit(VacancyFields):
    # Compare the form's original values to the locked database row.
    # No extra revision column or migration is required.
    expected: VacancySnapshot


class ManagedVacancy(VacancySnapshot):
    id: UUID
    status: Literal["draft", "published", "closed"]


def fail(status: int, detail: str) -> HTTPException:
    return HTTPException(status, detail, headers=PRIVATE_HEADERS)


@contextmanager
def vacancy_transaction():
    try:
        with db_connection() as connection, connection.transaction():
            yield connection
    except (psycopg.Error, KeyError) as error:
        logger.warning("Vacancy management failed (%s)", type(error).__name__)
        raise fail(503, "Could not load or save vacancies. Try again.") from error


def from_row(row) -> ManagedVacancy:
    vacancy_id, title, description, status, closes_at = row
    return ManagedVacancy(
        id=vacancy_id, title=title, description=description,
        status=status, closes_at=closes_at,
    )


def require_future(deadline: datetime):
    if deadline <= datetime.now(timezone.utc):
        raise fail(422, "Choose an application deadline in the future.")


@router.get("", response_model=list[ManagedVacancy])
def list_managed_vacancies(
    response: Response, recruiter: Account = Depends(require_recruiter),
):
    response.headers.update(PRIVATE_HEADERS)
    with vacancy_transaction() as connection:
        rows = connection.execute(LIST_SQL, (recruiter.id,)).fetchall()
    return [from_row(row) for row in rows]


@router.post("", response_model=ManagedVacancy, status_code=201)
def create_vacancy(
    fields: VacancyFields, response: Response,
    recruiter: Account = Depends(require_recruiter),
):
    response.headers.update(PRIVATE_HEADERS)
    require_future(fields.closes_at)
    with vacancy_transaction() as connection:
        # The staff dependency verifies identity and role. Recheck and lock the
        # role in the write transaction so revocation cannot race the creation.
        if connection.execute(ROLE_LOCK_SQL, (recruiter.id,)).fetchone() is None:
            raise fail(403, "Access denied.")
        saved = from_row(connection.execute(
            INSERT_SQL, (fields.title, fields.description, fields.closes_at),
        ).fetchone())
        # Both writes commit together; an assignment failure rolls back the draft.
        connection.execute(ASSIGN_SQL, (recruiter.id, saved.id))
    return saved


@router.patch("/{vacancy_id}", response_model=ManagedVacancy)
def edit_vacancy(
    vacancy_id: UUID, fields: VacancyEdit, response: Response,
    recruiter: Account = Depends(require_recruiter),
):
    response.headers.update(PRIVATE_HEADERS)
    require_future(fields.closes_at)
    with vacancy_transaction() as connection:
        row = connection.execute(LOCK_SQL, (recruiter.id, vacancy_id)).fetchone()
        if row is None:
            # Do not disclose whether a vacancy belongs to another recruiter.
            raise fail(404, "Vacancy not found.")
        current = from_row(row)
        if current.status != "draft":
            raise fail(409, "Only draft vacancies can be edited.")
        if (current.title, current.description, current.closes_at) != (
            fields.expected.title, fields.expected.description, fields.expected.closes_at,
        ):
            raise fail(409, "This draft changed. Reload it before editing again.")
        result = connection.execute(
            UPDATE_SQL, (fields.title, fields.description, fields.closes_at, vacancy_id),
        ).fetchone()
        if result is None:
            raise fail(409, "Only draft vacancies can be edited.")
        return from_row(result)
