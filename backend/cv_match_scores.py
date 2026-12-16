import logging
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.errors import SerializationFailure
from psycopg.types.json import Jsonb

from account import Account
from cv_match_scoring import SCORER_VERSION, score_cv_skills, supported_criteria
from cv_profiles import PRIVATE_HEADERS, ExtractedCv, read_cv_source
from cv_uploads import db_connection
from staff import require_recruiter
from vacancy_criteria import (
    ASSIGNED_VACANCY_SQL,
    CriteriaVersion,
    approval_response,
    criteria_key,
    read_latest_version,
    read_saved_draft,
)

router = APIRouter(
    prefix="/api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}"
)
logger = logging.getLogger(__name__)

READ_MATCH_SQL = """
    select result
    from hirewise.application_cv_matches
    where application_id = %s and cv_revision = %s
      and criteria_version_id = %s and scorer_version = %s
"""

INSERT_MATCH_SQL = """
    insert into hirewise.application_cv_matches (
        application_id, cv_revision, criteria_version_id, scorer_version, result
    )
    values (%s, %s, %s, %s, %s)
    on conflict (application_id, cv_revision, criteria_version_id, scorer_version)
    do nothing
"""


def read_approved_criteria(
    connection, recruiter_id: UUID, vacancy_id: UUID
) -> CriteriaVersion | None:
    # These reads use the same transaction snapshot as the saved CV profile.
    vacancy = connection.execute(
        ASSIGNED_VACANCY_SQL, (recruiter_id, vacancy_id)
    ).fetchone()
    if vacancy is None:
        raise HTTPException(404, "Application not found.", headers=PRIVATE_HEADERS)

    draft = read_saved_draft(connection, criteria_key(vacancy_id, vacancy[0]))
    latest = read_latest_version(connection, vacancy_id)
    approval = approval_response(draft, latest)
    return approval.approval if approval.status == "approved" else None


def load_match_score(
    recruiter_id: UUID, vacancy_id: UUID, application_id: UUID, *, calculate: bool
) -> dict:
    with db_connection() as connection, connection.transaction():
        # Read the applicant, draft and approval as of one point in time.
        connection.execute("set transaction isolation level repeatable read")
        source = read_cv_source(connection, recruiter_id, vacancy_id, application_id)
        if source is None:
            raise HTTPException(404, "Application not found.", headers=PRIVATE_HEADERS)

        _, _, status, profile, _, cv_revision, _ = source
        if status != "parsed" or profile is None or cv_revision is None:
            return {"status": "profile_unavailable"}

        approval = read_approved_criteria(connection, recruiter_id, vacancy_id)
        if approval is None:
            return {"status": "no_approved_criteria"}

        criteria = supported_criteria(approval.criteria)
        if criteria is None:
            return {"status": "unsupported_criteria"}

        versions = {
            "cv_revision": cv_revision,
            "criteria_version_id": approval.id,
            "criteria_version": approval.version,
            "scorer_version": SCORER_VERSION,
        }
        key = (application_id, cv_revision, approval.id, SCORER_VERSION)
        saved = connection.execute(READ_MATCH_SQL, key).fetchone()
        if saved is not None:
            result = saved[0]
        elif calculate:
            skills = ExtractedCv.model_validate(profile).skills
            result = score_cv_skills(skills, criteria)
            connection.execute(INSERT_MATCH_SQL, (*key, Jsonb(result)))
        else:
            return {"status": "not_scored", **versions}

        return {
            "status": "ready",
            **versions,
            "score": result["score"],
            "matched_weight": result["matched_weight"],
            "total_weight": result["total_weight"],
        }


@router.get("/cv-profile/match-score")
@router.post("/cv-profile/match-score")
def get_or_calculate_match_score(
    vacancy_id: UUID,
    application_id: UUID,
    request: Request,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> dict:
    response.headers.update(PRIVATE_HEADERS)
    calculate = request.method == "POST"
    try:
        try:
            return load_match_score(recruiter.id, vacancy_id, application_id, calculate=calculate)
        except SerializationFailure:
            # Another transaction may have saved this score. Start a fresh snapshot.
            return load_match_score(recruiter.id, vacancy_id, application_id, calculate=calculate)
    except (psycopg.Error, KeyError, ValueError) as error:
        logger.warning("CV match score unavailable (%s)", type(error).__name__)
        raise HTTPException(
            503, "Could not load the CV match score.", headers=PRIVATE_HEADERS
        ) from error
