import logging
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response

from account import Account
from cv_match_scores import match_transaction, read_approved_criteria
from cv_match_scoring import SCORER_VERSION, supported_criteria
from cv_profiles import PRIVATE_HEADERS
from staff import VacancyApplicantListItem, require_recruiter

router = APIRouter(prefix="/api/staff/recruiter/vacancies/{vacancy_id}")
logger = logging.getLogger(__name__)

READ_RANKED_APPLICANTS_SQL = """
    select application.id,
           application.first_name || ' ' || application.last_name,
           application.submitted_at,
           application.status,
           coalesce(profile.status = 'needs_review', false),
           (
               upload.id is not null
               and profile.status = 'parsed'
               and coalesce(profile.recruiter_profile, profile.profile) is not null
               and profile.revision is not null
           ) is true as profile_ready,
           score.application_id is not null as has_score,
           score.result -> 'score' as score_percent
    from hirewise.applications as application
    left join hirewise.cv_uploads as upload on upload.id = application.upload_id
    left join hirewise.application_cv_profiles as profile
      on profile.application_id = application.id
     and profile.upload_id = application.upload_id
    left join hirewise.application_cv_matches as score
      on score.application_id = application.id
     and score.cv_revision = profile.revision
     and score.criteria_version_id = %s::uuid
     and score.scorer_version = %s
    where application.vacancy_id = %s
    order by application.submitted_at desc, application.id
"""

MatchStatus = Literal[
    "ready",
    "not_scored",
    "profile_unavailable",
    "no_approved_criteria",
    "unsupported_criteria",
    "score_unavailable",
]


class RankedApplicant(VacancyApplicantListItem):
    match_status: MatchStatus
    match_score: int | None = None
    match_rank: int | None = None
    criteria_version: int | None = None


def load_ranked_applicants(recruiter_id: UUID, vacancy_id: UUID) -> list[RankedApplicant]:
    with match_transaction() as connection:
        # This checks vacancy assignment even when the vacancy has no applications.
        approval = read_approved_criteria(connection, recruiter_id, vacancy_id)
        blocked: MatchStatus | None = None
        if approval is None:
            blocked = "no_approved_criteria"
        elif supported_criteria(approval.criteria) is None:
            blocked = "unsupported_criteria"

        usable_approval = approval if blocked is None else None
        rows = connection.execute(
            READ_RANKED_APPLICANTS_SQL,
            (usable_approval.id if usable_approval else None, SCORER_VERSION, vacancy_id),
        ).fetchall()

    applicants = []
    for application_id, name, submitted_at, stage, needs_review, profile_ready, has_score, score in rows:
        if not profile_ready:
            match_status = "profile_unavailable"
        elif blocked is not None:
            match_status = blocked
        elif not has_score:
            match_status = "not_scored"
        elif type(score) is int and 0 <= score <= 100:
            match_status = "ready"
        else:
            match_status = "score_unavailable"

        applicants.append(RankedApplicant(
            application_id=application_id,
            candidate_name=name,
            submitted_at=submitted_at,
            status=stage,
            cv_needs_review=needs_review,
            match_status=match_status,
            match_score=score if match_status == "ready" else None,
            criteria_version=usable_approval.version if usable_approval else None,
        ))

    # A stable sort keeps the database's submission time and ID order for ties.
    applicants.sort(key=lambda applicant: 1 if applicant.match_score is None else -applicant.match_score)
    previous_score = None
    rank = 0
    for position, applicant in enumerate(applicants, start=1):
        if applicant.match_score is None:
            break
        if applicant.match_score != previous_score:
            rank = position
            previous_score = applicant.match_score
        applicant.match_rank = rank
    return applicants


@router.get("/ranked-applicants", response_model=list[RankedApplicant])
def list_ranked_applicants(
    vacancy_id: UUID,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> list[RankedApplicant]:
    response.headers.update(PRIVATE_HEADERS)
    try:
        return load_ranked_applicants(recruiter.id, vacancy_id)
    except (psycopg.Error, KeyError, ValueError) as error:
        logger.warning("Applicant ranking unavailable (%s)", type(error).__name__)
        raise HTTPException(
            503, "Could not load the applicant ranking.", headers=PRIVATE_HEADERS
        ) from error
