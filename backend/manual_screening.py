"""Human review of application evidence against a pinned criteria version."""
import logging
from contextlib import contextmanager
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from account import Account
from cv_uploads import db_connection
from screening_consent import PRIVATE_HEADERS, ai_allowed
from staff import require_recruiter
from vacancy_criteria import (
    approval_response, criteria_key, read_assigned_description, read_latest_version, read_saved_draft,
)

router = APIRouter(prefix="/api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}")
logger = logging.getLogger(__name__)


class ManualEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criterion: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    finding: Literal["supported", "not_established"]
    evidence: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class ManualReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criteria_version_id: UUID
    expected_review_id: UUID | None
    evidence: list[ManualEvidence] = Field(min_length=1, max_length=16)
    notes: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


@contextmanager
def review_transaction(
    recruiter_id: UUID, vacancy_id: UUID, application_id: UUID, *, saving: bool = False,
):
    try:
        with db_connection() as connection:
            description = read_assigned_description(
                connection, recruiter_id, vacancy_id, lock_for_approval=saving
            )
            application = connection.execute(
                """
                select status, ai_consent from hirewise.applications
                where id = %s and vacancy_id = %s for update
                """,
                (application_id, vacancy_id),
            ).fetchone()
            if application is None:
                raise HTTPException(404, "Application not found.", headers=PRIVATE_HEADERS)
            if ai_allowed(application[1]):
                raise HTTPException(409, "This application uses AI-assisted screening.", headers=PRIVATE_HEADERS)
            draft = read_saved_draft(connection, criteria_key(vacancy_id, description))
            current = approval_response(draft, read_latest_version(connection, vacancy_id))
            approval = current.approval if current.status == "approved" else None
            yield connection, application[0], approval
    except (psycopg.Error, KeyError) as error:
        logger.warning("Manual screening unavailable (%s)", type(error).__name__)
        raise HTTPException(503, "Manual screening is temporarily unavailable.", headers=PRIVATE_HEADERS) from error


def read_history(connection, application_id: UUID) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            """
            select review.id, review.criteria_version_id, version.version as criteria_version,
                   review.evidence, review.notes, review.reviewed_at
            from hirewise.application_manual_screening_reviews as review
            join hirewise.vacancy_criteria_versions as version on version.id = review.criteria_version_id
            where review.application_id = %s
            order by review.reviewed_at desc, review.id desc limit 20
            """,
            (application_id,),
        ).fetchall()


def manual_result(connection, application_id: UUID, stage: str, approval) -> dict:
    return {
        "approval": approval,
        "can_review": stage in {"submitted", "screening", "shortlisted"} and approval is not None,
        "reviews": read_history(connection, application_id),
    }


@router.get("/manual-screening")
def get_manual_screening(
    vacancy_id: UUID,
    application_id: UUID,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> dict:
    response.headers.update(PRIVATE_HEADERS)
    with review_transaction(recruiter.id, vacancy_id, application_id) as (connection, stage, approval):
        return manual_result(connection, application_id, stage, approval)


@router.post("/manual-screening", status_code=201)
def add_manual_screening_review(
    vacancy_id: UUID,
    application_id: UUID,
    review: ManualReview,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> dict:
    response.headers.update(PRIVATE_HEADERS)
    with review_transaction(recruiter.id, vacancy_id, application_id, saving=True) as (connection, stage, approval):
        if stage not in {"submitted", "screening", "shortlisted"}:
            raise HTTPException(409, "This application is closed for review.", headers=PRIVATE_HEADERS)
        if approval is None or approval.id != review.criteria_version_id:
            raise HTTPException(409, "The approved criteria changed. Reload the review.", headers=PRIVATE_HEADERS)
        prior = read_history(connection, application_id)
        if review.expected_review_id != (prior[0]["id"] if prior else None):
            raise HTTPException(409, "A newer manual review exists. Reload the review.", headers=PRIVATE_HEADERS)
        expected = {skill.name for skill in approval.criteria}
        entered = {item.criterion: item for item in review.evidence}
        if entered.keys() != expected or len(entered) != len(review.evidence):
            raise HTTPException(422, "Enter a finding and evidence for each approved criterion.", headers=PRIVATE_HEADERS)
        connection.execute(
            """
            insert into hirewise.application_manual_screening_reviews
                (vacancy_id, application_id, criteria_version_id, evidence, notes, reviewed_by)
            values (%s, %s, %s, %s, %s, %s)
            """,
            (vacancy_id, application_id, approval.id, Jsonb([
                entered[skill.name].model_dump() for skill in approval.criteria
            ]), review.notes, recruiter.id),
        )
        return manual_result(connection, application_id, stage, approval)
