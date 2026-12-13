import logging
from datetime import datetime
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from account import Account, get_my_account
from cv_uploads import db_connection

router = APIRouter()
logger = logging.getLogger(__name__)


def require_recruiter(account: Account = Depends(get_my_account)) -> Account:
    try:
        with db_connection() as connection:
            match = connection.execute(
                """
                select 1
                from hirewise.staff_roles
                where user_id = %s and role = 'recruiter'
                """,
                (account.id,),
            ).fetchone()
    except (psycopg.Error, KeyError) as error:
        logger.error("Recruiter role lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Staff access is temporarily unavailable.",
        ) from error

    if match is None:
        raise HTTPException(status_code=403, detail="Access denied.")

    return account


@router.get("/api/staff/recruiter", dependencies=[Depends(require_recruiter)])
def get_recruiter_access() -> dict[str, str]:
    return {"role": "recruiter"}


class AssignedVacancy(BaseModel):
    id: UUID
    title: str


class VacancyApplicant(BaseModel):
    application_id: UUID
    candidate_name: str
    submitted_at: datetime
    status: str


@router.get(
    "/api/staff/recruiter/vacancies",
    response_model=list[AssignedVacancy],
)
def list_assigned_vacancies(
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> list[AssignedVacancy]:
    try:
        with db_connection() as connection:
            rows = connection.execute(
                """
                select vacancy.id, vacancy.title
                from hirewise.recruiter_vacancy_assignments as assignment
                join hirewise.vacancies as vacancy
                  on vacancy.id = assignment.vacancy_id
                where assignment.recruiter_id = %s
                order by vacancy.title, vacancy.id
                """,
                (recruiter.id,),
            ).fetchall()
    except (psycopg.Error, KeyError) as error:
        logger.error("Assigned vacancy lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Could not load assigned vacancies.",
        ) from error

    response.headers["Cache-Control"] = "no-store"
    return [AssignedVacancy(id=vacancy_id, title=title) for vacancy_id, title in rows]


@router.get(
    "/api/staff/recruiter/vacancies/{vacancy_id}/applicants",
    response_model=list[VacancyApplicant],
)
def list_vacancy_applicants(
    vacancy_id: UUID,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> list[VacancyApplicant]:
    try:
        with db_connection() as connection:
            rows = connection.execute(
                """
                select application.id,
                       application.first_name || ' ' || application.last_name,
                       application.submitted_at,
                       application.status
                from hirewise.recruiter_vacancy_assignments as assignment
                left join hirewise.applications as application
                  on application.vacancy_id = assignment.vacancy_id
                where assignment.recruiter_id = %s
                  and assignment.vacancy_id = %s
                order by application.submitted_at desc, application.id
                """,
                (recruiter.id, vacancy_id),
            ).fetchall()
    except (psycopg.Error, KeyError) as error:
        logger.error("Vacancy applicant lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Could not load applicants.",
        ) from error

    if not rows:
        raise HTTPException(
            status_code=404,
            detail="Vacancy not found.",
            headers={"Cache-Control": "no-store"},
        )

    response.headers["Cache-Control"] = "no-store"
    return [
        VacancyApplicant(
            application_id=application_id,
            candidate_name=candidate_name,
            submitted_at=submitted_at,
            status=status,
        )
        for application_id, candidate_name, submitted_at, status in rows
        if application_id is not None
    ]


class VacancyApplicantDetail(VacancyApplicant):
    vacancy_id: UUID
    vacancy_title: str


@router.get(
    "/api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}",
    response_model=VacancyApplicantDetail,
)
def get_vacancy_applicant_detail(
    vacancy_id: UUID,
    application_id: UUID,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> VacancyApplicantDetail:
    try:
        with db_connection() as connection:
            row = connection.execute(
                """
                select application.id,
                       application.first_name || ' ' || application.last_name,
                       application.submitted_at,
                       application.status,
                       vacancy.id,
                       vacancy.title
                from hirewise.recruiter_vacancy_assignments as assignment
                join hirewise.applications as application
                  on application.vacancy_id = assignment.vacancy_id
                join hirewise.vacancies as vacancy
                  on vacancy.id = assignment.vacancy_id
                where assignment.recruiter_id = %s
                  and assignment.vacancy_id = %s
                  and application.id = %s
                """,
                (recruiter.id, vacancy_id, application_id),
            ).fetchone()
    except (psycopg.Error, KeyError) as error:
        logger.error("Applicant detail lookup failed (%s)", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Could not load application details.",
        ) from error

    if row is None:
        raise HTTPException(
            status_code=404,
            detail="Application not found.",
            headers={"Cache-Control": "no-store"},
        )

    found_id, candidate_name, submitted_at, status, found_vacancy_id, vacancy_title = row
    response.headers["Cache-Control"] = "no-store"
    return VacancyApplicantDetail(
        application_id=found_id,
        candidate_name=candidate_name,
        submitted_at=submitted_at,
        status=status,
        vacancy_id=found_vacancy_id,
        vacancy_title=vacancy_title,
    )