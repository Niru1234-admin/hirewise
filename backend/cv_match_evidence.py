import logging
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response
from psycopg.errors import SerializationFailure
from pydantic import BaseModel, ConfigDict, StringConstraints

from account import Account
from cv_match_scores import MatchKey, match_transaction, read_match_inputs, read_stored_match
from cv_match_scoring import WEIGHTS, WEIGHTED_SCORER_VERSION
from cv_profiles import PRIVATE_HEADERS, ExtractedCv
from skill_matching import canonical_skill_key, is_skill_heading, mentions_skill, recorded_skill_keys
from staff import require_recruiter

router = APIRouter(
    prefix="/api/staff/recruiter/vacancies/{vacancy_id}/applicants/{application_id}"
)
logger = logging.getLogger(__name__)

GapBasis = Literal["candidate_confirmation", "skills_assessment"]
MATCH_KEY_FILTER = """
    application_id = %s and cv_revision = %s
    and criteria_version_id = %s and scorer_version = %s
"""
READ_REVIEWS_SQL = f"""
    select criterion, basis, confirmed_at
    from hirewise.application_cv_skill_gap_reviews
    where {MATCH_KEY_FILTER}
"""
SAVE_REVIEW_SQL = """
    insert into hirewise.application_cv_skill_gap_reviews (
        application_id, cv_revision, criteria_version_id, scorer_version,
        criterion, basis, confirmed_by
    )
    values (%s, %s, %s, %s, %s, %s, %s)
    on conflict (application_id, cv_revision, criteria_version_id, scorer_version, criterion)
    do update set basis = excluded.basis, confirmed_by = excluded.confirmed_by,
                  confirmed_at = now()
"""
CLEAR_REVIEW_SQL = f"""
    delete from hirewise.application_cv_skill_gap_reviews
    where {MATCH_KEY_FILTER} and criterion = %s
"""


class GapReviewChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cv_revision: UUID
    criteria_version_id: UUID
    scorer_version: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    criterion: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    expected_basis: GapBasis | None
    basis: GapBasis | None


def stale_evidence() -> HTTPException:
    return HTTPException(
        409, "The saved score or skill review changed. Reload the score.", headers=PRIVATE_HEADERS
    )


def read_reviews(connection, key: MatchKey) -> dict:
    return {
        criterion: {"basis": basis, "confirmed_at": confirmed_at}
        for criterion, basis, confirmed_at in connection.execute(READ_REVIEWS_SQL, key).fetchall()
    }


def review_gap(
    connection, key: MatchKey, result: dict, reviews: dict,
    change: GapReviewChange, recruiter_id: UUID,
) -> dict:
    criterion = next(
        (item for item in result["evidence"] if item["criterion"] == change.criterion), None
    )
    if criterion is None or criterion["status"] != "missing_evidence":
        raise HTTPException(
            422, "Choose a criterion with missing CV evidence.", headers=PRIVATE_HEADERS
        )

    review = reviews.get(change.criterion)
    current_basis = review["basis"] if review else None
    if current_basis == change.basis:
        return reviews
    if current_basis != change.expected_basis:
        raise stale_evidence()

    review_key = (*key, change.criterion)
    if change.basis is None:
        connection.execute(CLEAR_REVIEW_SQL, review_key)
    else:
        connection.execute(SAVE_REVIEW_SQL, (*review_key, change.basis, recruiter_id))
    return read_reviews(connection, key)


def evidence_rows(result: dict, stored_profile: dict, reviews: dict, weights: dict[str, int] | None = None) -> list[dict]:
    profile = ExtractedCv.model_validate(stored_profile)
    references: dict[str, set[tuple[int, str]]] = {}
    for skill in profile.skills:
        for key in recorded_skill_keys(skill.text):
            references.setdefault(key, set()).add((skill.page, skill.text))

    context_entries = [
        (entry, recorded_skill_keys(entry.text))
        for entry in profile.experience
        if not is_skill_heading(entry.text)
    ]
    evidence = []
    for item in result["evidence"]:
        weight = weights[item["criterion"]] if weights is not None else WEIGHTS[item["priority"]]
        review = reviews.get(item["criterion"]) if item["status"] == "missing_evidence" else None
        matched = item["status"] == "supported"
        key_name = canonical_skill_key(item["criterion"])
        recorded = references.get(key_name, ())
        context = sorted({
            (entry.page, entry.text)
            for entry, bare_labels in context_entries
            if key_name not in bare_labels and mentions_skill(entry.text, key_name)
        })
        evidence.append({
            **item,
            "status": "confirmed_gap" if review else item["status"],
            "weight": weight,
            "matched_weight": weight if matched else 0,
            "references": [
                {"page": page, "text": text}
                for page, text in sorted(recorded) if matched and page in item["pages"]
            ],
            "context_references": [
                {"page": page, "text": text} for page, text in context[:5]
            ],
            "more_context_references": len(context) > 5,
            "gap_review": review,
        })
    return evidence


def load_match_evidence(
    recruiter_id: UUID, vacancy_id: UUID, application_id: UUID,
    change: GapReviewChange | None = None,
) -> dict:
    try:
        with match_transaction() as connection:
            inputs = read_match_inputs(connection, recruiter_id, vacancy_id, application_id)
            if isinstance(inputs, str):
                if change is not None:
                    raise stale_evidence()
                return {"status": inputs}

            key = inputs.key(application_id)
            if change is not None and key[1:] != (
                change.cv_revision, change.criteria_version_id, change.scorer_version
            ):
                raise stale_evidence()

            versions = inputs.versions()
            result = read_stored_match(connection, key)
            if result is None:
                if change is not None:
                    raise stale_evidence()
                return {"status": "not_scored", **versions}

            reviews = read_reviews(connection, key)
            if change is not None:
                reviews = review_gap(connection, key, result, reviews, change, recruiter_id)
            return {
                "status": "ready",
                **versions,
                "evidence": evidence_rows(
                    result, inputs.profile, reviews,
                    {skill.name: skill.weight_bps for skill in inputs.criteria.values()}
                    if key[3] == WEIGHTED_SCORER_VERSION else None,
                ),
            }
    except SerializationFailure as error:
        raise stale_evidence() from error
    except (psycopg.Error, KeyError, ValueError) as error:
        logger.warning("CV match evidence unavailable (%s)", type(error).__name__)
        raise HTTPException(
            503, "Could not load or save match evidence.", headers=PRIVATE_HEADERS
        ) from error


@router.get("/cv-profile/match-score/evidence")
def get_match_evidence(
    vacancy_id: UUID,
    application_id: UUID,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> dict:
    response.headers.update(PRIVATE_HEADERS)
    return load_match_evidence(recruiter.id, vacancy_id, application_id)


@router.patch("/cv-profile/match-score/evidence")
def update_match_evidence(
    vacancy_id: UUID,
    application_id: UUID,
    change: GapReviewChange,
    response: Response,
    recruiter: Account = Depends(require_recruiter),
) -> dict:
    response.headers.update(PRIVATE_HEADERS)
    return load_match_evidence(recruiter.id, vacancy_id, application_id, change)
