import logging
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, EmailStr, HttpUrl, StringConstraints

from account import Account, get_my_account
from cv_uploads import db_connection
from screening_consent import AI_NOTICE_VERSION, ConsentChoice

from datetime import datetime
from psycopg.rows import dict_row

router = APIRouter()
logger = logging.getLogger(__name__)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]
CoverLetter = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
ProfileLink = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class ApplicationRequest(BaseModel):
    first_name: Name
    last_name: Name
    email: EmailStr
    phone_number: Phone | None = None
    cover_letter: CoverLetter | None = None
    linkedin_url: ProfileLink | None = None
    upload_id: UUID
    ai_consent: ConsentChoice
    ai_notice_version: Literal[AI_NOTICE_VERSION]


class ApplicationResult(BaseModel):
    application_id: UUID
    status: Literal["submitted"] = "submitted"

class CandidateApplicationSummary(BaseModel):
    application_id: UUID
    vacancy_title: str
    submitted_at: datetime
    status: str

def reject(status_code: int, code: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code})


def submit_application(
    vacancy_id: UUID, data: ApplicationRequest, candidate_id: UUID
) -> tuple[UUID, bool]:
    with db_connection() as connection:
        vacancy = connection.execute(
            """
            select id from hirewise.vacancies
            where id = %s
            for share
            """,
            (vacancy_id,),
        ).fetchone()

        public_vacancy = connection.execute(
            "select 1 from hirewise.public_vacancy_details where id = %s",
            (vacancy_id,),
        ).fetchone()

        if vacancy is None or public_vacancy is None:
            raise reject(404, "vacancy_not_found")

        upload = connection.execute(
            """
            select consumed_at, verified_sha256 is not null
            from hirewise.cv_uploads
            where id = %s and vacancy_id = %s and candidate_id = %s
            for update
            """,
            (data.upload_id, vacancy_id, candidate_id),
        ).fetchone()

        if upload is None:
            raise reject(409, "upload_unavailable")

        if upload[0] is not None:
            existing = connection.execute(
                """
                select id, ai_consent, ai_notice_version from hirewise.applications
                where upload_id = %s
                  and vacancy_id = %s
                  and candidate_id = %s
                  and normalized_email = lower(btrim(%s))
                """,
                (data.upload_id, vacancy_id, candidate_id, str(data.email)),
            ).fetchone()

            if existing is None:
                raise reject(409, "submission_conflict")

            # A replay can acknowledge a legacy submission without recording
            # consent on the historical snapshot.
            if existing[1] is not None and existing[1:] != (data.ai_consent, data.ai_notice_version):
                raise reject(409, "submission_conflict")

            return existing[0], False

        if not upload[1]:
            raise reject(409, "upload_unavailable")

        is_open = connection.execute(
            """
            select 1 from hirewise.vacancies
            where id = %s and status = 'published' and closes_at > clock_timestamp()
            """,
            (vacancy_id,),
        ).fetchone()

        if is_open is None:
            raise reject(409, "vacancy_closed")

        unexpired_upload = connection.execute(
            """
            select 1 from hirewise.cv_uploads
            where id = %s and expires_at > clock_timestamp()
            """,
            (data.upload_id,),
        ).fetchone()

        if unexpired_upload is None:
            raise reject(409, "upload_unavailable")

        created = connection.execute(
            """
            insert into hirewise.applications
                (vacancy_id, upload_id, candidate_id, first_name, last_name,
                 email, phone_number, cover_letter, linkedin_url,
                 ai_consent, ai_consent_at, ai_notice_version)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp(), %s)
            on conflict (vacancy_id, candidate_id) do nothing
            returning id
            """,
            (
                vacancy_id, data.upload_id, candidate_id, data.first_name,
                data.last_name, str(data.email), data.phone_number or None,
                data.cover_letter or None, data.linkedin_url or None,
                data.ai_consent, data.ai_notice_version,
            ),
        ).fetchone()

        if created is None:
            raise reject(409, "already_applied")

        connection.execute(
            """
            update hirewise.cv_uploads
            set consumed_at = clock_timestamp()
            where id = %s
            """,
            (data.upload_id,),
        )

        return created[0], True


@router.post(
    "/api/vacancies/{vacancy_id}/applications",
    status_code=201,
    response_model=ApplicationResult,
)
def create_application(
    vacancy_id: UUID,
    data: ApplicationRequest,
    response: Response,
    account: Account = Depends(get_my_account),
) -> ApplicationResult:
    if data.linkedin_url:
        try:
            url = HttpUrl(data.linkedin_url)
        except ValueError as exc:
            raise reject(422, "invalid_linkedin_url") from exc

        if url.host not in {"linkedin.com", "www.linkedin.com"}:
            raise reject(422, "invalid_linkedin_url")

    try:
        application_id, created = submit_application(vacancy_id, data, account.id)
    except (psycopg.Error, KeyError) as exc:
        logger.error("Application submission failed (%s)", type(exc).__name__)
        raise reject(503, "service_unavailable") from exc

    if not created:
        response.status_code = 200

    return ApplicationResult(application_id=application_id)

def read_candidate_applications(candidate_id: UUID) -> list[dict]:
    with db_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                select
                    application.id as application_id,
                    vacancy.title as vacancy_title,
                    application.submitted_at,
                    application.status
                from hirewise.applications as application
                join hirewise.vacancies as vacancy
                    on vacancy.id = application.vacancy_id
                where application.candidate_id = %s
                order by application.submitted_at desc, application.id desc
                """,
                (candidate_id,),
            )
            return cursor.fetchall()


@router.get("/api/me/applications", response_model=list[CandidateApplicationSummary])
def list_my_applications(
    account: Account = Depends(get_my_account),
) -> list[dict]:
    try:
        return read_candidate_applications(account.id)
    except (psycopg.Error, KeyError) as error:
        logger.error("Application history lookup failed (%s)", type(error).__name__)
        raise reject(503, "service_unavailable") from error