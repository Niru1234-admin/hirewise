import logging
from datetime import datetime
from typing import Literal
from uuid import UUID

import httpx
import psycopg
from psycopg import sql
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from account import Account, get_my_account
from applicant_filters import (
    ApplicantFilters, CURRENT_CV_SKILLS_COLUMN, CV_NEEDS_REVIEW, read_applicant_filters,
)
from cv_file_security import CvVerificationUnavailable, UnsafeCv
from screening_consent import ConsentChoice
from cv_uploads import db_connection, read_candidate_cv_pdf
from interview_lifecycle import cancel_future_interviews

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


class VacancyApplicantListItem(VacancyApplicant):
    cv_needs_review: bool


@router.get(
    "/api/staff/recruiter/vacancies/{vacancy_id}/applicants",
    response_model=list[VacancyApplicantListItem],
)
def list_vacancy_applicants(
    vacancy_id: UUID,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
    filters: ApplicantFilters = Depends(read_applicant_filters),
) -> list[VacancyApplicantListItem]:
    query = sql.SQL("""
        select application.id,
               application.first_name || ' ' || application.last_name,
               application.submitted_at,
               application.status,
               {CV_NEEDS_REVIEW}
               {skill_column}
        from hirewise.recruiter_vacancy_assignments as assignment
        left join hirewise.applications as application
          on application.vacancy_id = assignment.vacancy_id
        left join hirewise.application_cv_profiles as profile
          on profile.application_id = application.id
         and profile.upload_id = application.upload_id
        where assignment.recruiter_id = %s
          and assignment.vacancy_id = %s
        order by application.submitted_at desc, application.id
    """).format(
        CV_NEEDS_REVIEW=sql.SQL(CV_NEEDS_REVIEW),
        skill_column=sql.SQL(CURRENT_CV_SKILLS_COLUMN if filters.skill else ""),
    )
    try:
        with db_connection() as connection:
            rows = connection.execute(query.as_string(), (recruiter.id, vacancy_id)).fetchall()
    except (psycopg.Error, KeyError) as error:
        logger.warning("Could not load vacancy applicants (%s)", type(error).__name__)
        raise HTTPException(503, "Could not load applicants.") from error

    if not rows:
        raise HTTPException(
            404, "Vacancy not found.", headers={"Cache-Control": "no-store"}
        )

    response.headers["Cache-Control"] = "no-store"
    if filters.name or filters.stage or filters.skill:
        matching_rows = []
        for row in rows:
            application_id, candidate_name, _, status, _, *skill_data = row
            if application_id is None:
                continue
            cv_skills = skill_data[0] if skill_data else None
            if filters.matches(candidate_name, status, cv_skills):
                # Keep the five columns consumed by the existing response mapper.
                matching_rows.append(row[:5])
        rows = matching_rows

    return [
        VacancyApplicantListItem(
            application_id=application_id,
            candidate_name=candidate_name,
            submitted_at=submitted_at,
            status=status,
            cv_needs_review=cv_needs_review,
        )
        for application_id, candidate_name, submitted_at, status, cv_needs_review in rows
        if application_id is not None
    ]

class VacancyApplicantDetail(VacancyApplicant):
    vacancy_id: UUID
    vacancy_title: str
    ai_consent: ConsentChoice | None = None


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
                       vacancy.title,
                       application.ai_consent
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

    found_id, candidate_name, submitted_at, status, found_vacancy_id, vacancy_title, ai_consent = row
    response.headers["Cache-Control"] = "no-store"
    return VacancyApplicantDetail(
        application_id=found_id,
        candidate_name=candidate_name,
        submitted_at=submitted_at,
        status=status,
        vacancy_id=found_vacancy_id,
        vacancy_title=vacancy_title,
        ai_consent=ai_consent,
    )

class ApplicantStageChange(BaseModel):
    expected_status: Literal["submitted", "screening", "shortlisted"]
    status: Literal["screening", "shortlisted", "rejected"]
    reason: str = Field(min_length=1, max_length=500)


class ApplicantStageResult(BaseModel):
    status: Literal["screening", "shortlisted", "rejected"]


ALLOWED_APPLICATION_STAGE_CHANGES = {
    "submitted": {"screening", "rejected"},
    "screening": {"shortlisted", "rejected"},
    "shortlisted": {"rejected"},
}


@router.patch(
    "/api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}/stage",
    response_model=ApplicantStageResult,
)
def update_vacancy_applicant_stage(
    vacancy_id: UUID,
    application_id: UUID,
    change: ApplicantStageChange,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
):
    reason = change.reason.strip()
    if not reason:
        raise HTTPException(422, "Enter a reason for the stage change.")

    if change.status not in ALLOWED_APPLICATION_STAGE_CHANGES[change.expected_status]:
        raise HTTPException(422, "Choose a valid stage change.")

    try:
        with db_connection() as connection, connection.transaction():
            row = connection.execute(
                """
                select application.status::text
                from hirewise.recruiter_vacancy_assignments as assignment
                join hirewise.staff_roles as staff
                  on staff.user_id = assignment.recruiter_id and staff.role = 'recruiter'
                join hirewise.applications as application
                  on application.vacancy_id = assignment.vacancy_id
                where assignment.recruiter_id = %s
                  and assignment.vacancy_id = %s
                  and application.id = %s
                for update of application
                for share of assignment, staff
                """,
                (recruiter.id, vacancy_id, application_id),
            ).fetchone()

            if row is None:
                raise HTTPException(404, "Application not found.")

            current_status = row[0]
            if current_status != change.expected_status:
                raise HTTPException(
                    409, "This application stage has changed. Reload and try again."
                )

            connection.execute(
                """
                update hirewise.applications
                set status = %s
                where id = %s
                """,
                (change.status, application_id),
            )

            connection.execute(
                """
                insert into hirewise.application_stage_history (
                    application_id, changed_by, previous_status, new_status, reason
                )
                values (%s, %s, %s, %s, %s)
                """,
                (
                    application_id,
                    recruiter.id,
                    current_status,
                    change.status,
                    reason,
                ),
            )
            if change.status == "rejected":
                cancel_future_interviews(connection, application_id, recruiter.id, "The application was rejected.")
    except (psycopg.Error, KeyError) as error:
        logger.error("Application stage update failed (%s)", type(error).__name__)
        raise HTTPException(503, "Could not save the application stage.") from error

    response.headers["Cache-Control"] = "no-store"
    return ApplicantStageResult(status=change.status)

@router.get(
    "/api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}/cv",
    response_class=Response,
)
def get_vacancy_applicant_cv(
    vacancy_id: UUID,
    application_id: UUID,
    recruiter: Account = Depends(require_recruiter),
) -> Response:
    try:
        with db_connection() as connection:
            row = connection.execute(
                """
                select upload.storage_key, upload.verified_sha256
                from hirewise.recruiter_vacancy_assignments as assignment
                join hirewise.applications as application
                  on application.vacancy_id = assignment.vacancy_id
                join hirewise.cv_uploads as upload
                  on upload.id = application.upload_id
                where assignment.recruiter_id = %s
                  and assignment.vacancy_id = %s
                  and application.id = %s
                """,
                (recruiter.id, vacancy_id, application_id),
            ).fetchone()
    except (psycopg.Error, KeyError) as error:
        logger.warning("Applicant CV lookup failed (%s)", type(error).__name__)
        raise HTTPException(503, "Could not load the submitted CV.") from error

    if row is None or not row[0]:
        raise HTTPException(404, "CV not found.")

    try:
        pdf = read_candidate_cv_pdf(*row)
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 404:
            raise HTTPException(404, "CV not found.") from error

        logger.warning("Applicant CV storage returned %s", error.response.status_code)
        raise HTTPException(503, "Could not load the submitted CV.") from error
    except UnsafeCv as error:
        raise HTTPException(422, "This CV could not be verified.") from error
    except (httpx.RequestError, KeyError, ValueError, CvVerificationUnavailable) as error:
        logger.warning("Applicant CV read failed (%s)", type(error).__name__)
        raise HTTPException(503, "Could not load the submitted CV.") from error

    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": 'inline; filename="submitted-cv.pdf"',
            "X-Content-Type-Options": "nosniff",
        },
    )
