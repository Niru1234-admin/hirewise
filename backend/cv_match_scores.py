import logging
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.errors import SerializationFailure
from psycopg.types.json import Jsonb

from account import Account
from cv_match_scoring import (
    SCORER_VERSION, WEIGHTED_SCORER_VERSION, score_cv_skills, supported_criteria,
)
from cv_profiles import PRIVATE_HEADERS, ExtractedCv, read_cv_source
from cv_uploads import db_connection
from screening_consent import ai_allowed
from staff import require_recruiter
from vacancy_criteria import (
    ASSIGNED_VACANCY_SQL,
    CriteriaVersion,
    SavedSkill,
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


MatchKey = tuple[UUID, UUID, UUID, str]
UnavailableStatus = Literal[
    "manual_screening", "profile_unavailable", "skills_review_required", "no_approved_criteria", "unsupported_criteria"
]


@dataclass(frozen=True)
class MatchInputs:
    cv_revision: UUID
    profile: dict
    approval: CriteriaVersion
    criteria: dict[str, SavedSkill]

    def key(self, application_id: UUID) -> MatchKey:
        return (application_id, self.cv_revision, self.approval.id, scorer_version(self.approval))

    def versions(self) -> dict:
        return {
            "cv_revision": self.cv_revision,
            "criteria_version_id": self.approval.id,
            "criteria_version": self.approval.version,
            "scorer_version": scorer_version(self.approval),
        }


def scorer_version(approval: CriteriaVersion) -> str:
    return WEIGHTED_SCORER_VERSION if approval.criteria[0].weight_bps is not None else SCORER_VERSION


def has_prior_score(connection, application_id: UUID, current_version_id: UUID | None) -> bool:
    return connection.execute(
        """
        select exists (
            select 1 from hirewise.application_cv_matches
            where application_id = %s and criteria_version_id is distinct from %s
        )
        """,
        (application_id, current_version_id),
    ).fetchone()[0]


@contextmanager
def match_transaction():
    with db_connection() as connection, connection.transaction():
        # The profile, draft and approval share one database snapshot.
        connection.execute("set transaction isolation level repeatable read")
        yield connection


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


def read_match_inputs(
    connection, recruiter_id: UUID, vacancy_id: UUID, application_id: UUID
) -> MatchInputs | UnavailableStatus:
    source = read_cv_source(connection, recruiter_id, vacancy_id, application_id)
    if source is None:
        raise HTTPException(404, "Application not found.", headers=PRIVATE_HEADERS)

    _, _, status, profile, _, cv_revision, _, skills_verified, consent, _ = source
    if not ai_allowed(consent):
        return "manual_screening"
    if status != "parsed" or profile is None or cv_revision is None:
        return "profile_unavailable"
    if not skills_verified:
        return "skills_review_required"

    approval = read_approved_criteria(connection, recruiter_id, vacancy_id)
    if approval is None:
        return "no_approved_criteria"

    criteria = supported_criteria(approval.criteria)
    if criteria is None:
        return "unsupported_criteria"

    return MatchInputs(cv_revision, profile, approval, criteria)


def read_stored_match(connection, key: MatchKey) -> dict | None:
    row = connection.execute(READ_MATCH_SQL, key).fetchone()
    return row[0] if row is not None else None


def load_match_score(
    recruiter_id: UUID, vacancy_id: UUID, application_id: UUID, *, calculate: bool
) -> dict:
    with match_transaction() as connection:
        inputs = read_match_inputs(connection, recruiter_id, vacancy_id, application_id)
        if isinstance(inputs, str):
            outdated = inputs == "no_approved_criteria" and has_prior_score(connection, application_id, None)
            if outdated:
                return {"status": "outdated", "can_calculate": False}
            return {"status": inputs}

        versions = inputs.versions()
        key = inputs.key(application_id)
        result = read_stored_match(connection, key)
        if result is None:
            if not calculate:
                if has_prior_score(connection, application_id, inputs.approval.id):
                    return {"status": "outdated", "can_calculate": True, **versions}
                return {"status": "not_scored", **versions}
            skills = ExtractedCv.model_validate(inputs.profile).skills
            result = score_cv_skills(skills, inputs.criteria)
            connection.execute(INSERT_MATCH_SQL, (*key, Jsonb(result)))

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
