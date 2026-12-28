import logging
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response

from account import Account
from applicant_filters import (
    ApplicantFilters, CURRENT_CV_SKILLS_COLUMN, CV_NEEDS_REVIEW, read_applicant_filters,
)
from cv_match_scores import match_transaction, read_approved_criteria, scorer_version
from cv_match_scoring import SCORER_VERSION, WEIGHTED_SCORER_VERSION, supported_criteria
from cv_profiles import PRIVATE_HEADERS
from staff import VacancyApplicantListItem, require_recruiter

router = APIRouter(prefix="/api/staff/recruiter/vacancies/{vacancy_id}")
logger = logging.getLogger(__name__)

RANKED_APPLICANTS_SQL_TEMPLATE = """
    select application.id,
           application.first_name || ' ' || application.last_name,
           application.submitted_at,
           application.status,
           {needs_review},
           (
               upload.id is not null
               and profile.status = 'parsed'
               and coalesce(profile.recruiter_profile, profile.profile) is not null
               and profile.revision is not null
           ) is true as profile_ready,
           score.application_id is not null as has_score,
           score.result -> 'score' as score_percent,
           application.ai_consent,
           case when application.ai_consent = 'accepted' and score.application_id is null then
               exists (
                   select 1 from hirewise.application_cv_matches as prior
                   where prior.application_id = application.id
                     and prior.criteria_version_id is distinct from %s::uuid
               )
           else false end as has_prior_score
           {skill_column}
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
READ_RANKED_APPLICANTS_SQL = RANKED_APPLICANTS_SQL_TEMPLATE.format(
    needs_review=CV_NEEDS_REVIEW, skill_column=""
)
READ_RANKED_APPLICANTS_WITH_SKILLS_SQL = RANKED_APPLICANTS_SQL_TEMPLATE.format(
    needs_review=CV_NEEDS_REVIEW, skill_column=CURRENT_CV_SKILLS_COLUMN
)

MatchStatus = Literal[
    "ready",
    "manual_screening",
    "outdated",
    "not_scored",
    "profile_unavailable",
    "skills_review_required",
    "withdrawn",
    "no_approved_criteria",
    "unsupported_criteria",
    "score_unavailable",
]


class RankedApplicant(VacancyApplicantListItem):
    match_status: MatchStatus
    match_score: int | float | None = None
    match_rank: int | None = None
    criteria_version: int | None = None


def load_ranked_applicants(
    recruiter_id: UUID,
    vacancy_id: UUID,
    filters: ApplicantFilters = ApplicantFilters(),
) -> list[RankedApplicant]:
    with match_transaction() as connection:
        # This checks vacancy assignment even when the vacancy has no applications.
        approval = read_approved_criteria(connection, recruiter_id, vacancy_id)
        blocked: MatchStatus | None = None
        if approval is None:
            blocked = "no_approved_criteria"
        elif supported_criteria(approval.criteria) is None:
            blocked = "unsupported_criteria"

        usable_approval = approval if blocked is None else None
        query = READ_RANKED_APPLICANTS_WITH_SKILLS_SQL if filters.skill else READ_RANKED_APPLICANTS_SQL
        version = scorer_version(usable_approval) if usable_approval else SCORER_VERSION
        rows = connection.execute(
            query,
            (usable_approval.id if usable_approval else None,
             usable_approval.id if usable_approval else None,
             version, vacancy_id),
        ).fetchall()

    applicants = []
    visible_ids = set()
    for row in rows:
        (application_id, name, submitted_at, stage, needs_review, profile_ready,
         has_score, score, consent, has_prior_score, *skill_data) = row
        cv_skills = skill_data[0] if skill_data else None
        if filters.matches(name, stage, cv_skills):
            visible_ids.add(application_id)

        if stage == "withdrawn":
            match_status = "withdrawn"
        elif consent != "accepted":
            match_status = "manual_screening"
        elif has_prior_score:
            match_status = "outdated"
        elif not profile_ready:
            match_status = "profile_unavailable"
        elif needs_review:
            match_status = "skills_review_required"
        elif blocked is not None:
            match_status = blocked
        elif not has_score:
            match_status = "not_scored"
        elif (type(score) is int or (version == WEIGHTED_SCORER_VERSION and type(score) is float)) and 0 <= score <= 100:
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
            criteria_version=usable_approval.version if usable_approval and stage != "withdrawn" and consent == "accepted" else None,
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
    # Show the vacancy-wide rank even when the filters hide higher-scoring rows.
    return [applicant for applicant in applicants if applicant.application_id in visible_ids]


@router.get("/ranked-applicants", response_model=list[RankedApplicant])
def list_ranked_applicants(
    vacancy_id: UUID,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
    filters: ApplicantFilters = Depends(read_applicant_filters),
) -> list[RankedApplicant]:
    response.headers.update(PRIVATE_HEADERS)
    try:
        return load_ranked_applicants(recruiter.id, vacancy_id, filters)
    except (psycopg.Error, KeyError, ValueError) as error:
        logger.warning("Applicant ranking unavailable (%s)", type(error).__name__)
        raise HTTPException(
            503, "Could not load the applicant ranking.", headers=PRIVATE_HEADERS
        ) from error
