from typing import Literal, TypedDict

from cv_profiles import ExtractedItem
from vacancy_criteria import SavedSkill, normalized_text

SCORER_VERSION = "exact-skills-v1"
WEIGHTS = {"must_have": 2, "nice_to_have": 1}
SKILL_CATALOG = {
    normalized_text(name): name
    for name in (
        "Python", "SQL", "Git", "JavaScript", "TypeScript", "React",
        "HTML", "CSS", "FastAPI", "PostgreSQL", "Docker", "Linux",
    )
}


class SkillEvidence(TypedDict):
    criterion: str
    priority: Literal["must_have", "nice_to_have"]
    status: Literal["supported", "missing_evidence"]
    pages: list[int]


class ScoreResult(TypedDict):
    score: int
    matched_weight: int
    total_weight: int
    evidence: list[SkillEvidence]


def supported_criteria(criteria: list[SavedSkill]) -> dict[str, SavedSkill] | None:
    by_name = {}
    for criterion in criteria:
        key = normalized_text(criterion.name)
        if key not in SKILL_CATALOG or key in by_name:
            return None
        by_name[key] = criterion
    return by_name or None


def recorded_skill_keys(text: str) -> list[str]:
    # A grouped entry must consist entirely of recognized skill labels.
    keys = [normalized_text(label) for label in text.split(",")]
    return keys if all(key in SKILL_CATALOG for key in keys) else []


def score_cv_skills(
    skills: list[ExtractedItem], criteria: dict[str, SavedSkill]
) -> ScoreResult:
    skill_pages: dict[str, set[int]] = {}
    for skill in skills:
        for key in recorded_skill_keys(skill.text):
            if key in criteria:
                skill_pages.setdefault(key, set()).add(skill.page)

    evidence: list[SkillEvidence] = []
    matched_weight = 0
    total_weight = 0
    for key, criterion in criteria.items():
        pages = sorted(skill_pages.get(key, ()))
        weight = WEIGHTS[criterion.priority]
        total_weight += weight
        if pages:
            matched_weight += weight
        evidence.append({
            "criterion": SKILL_CATALOG[key],
            "priority": criterion.priority,
            "status": "supported" if pages else "missing_evidence",
            "pages": pages,
        })

    return {
        "score": round(100 * matched_weight / total_weight),
        "matched_weight": matched_weight,
        "total_weight": total_weight,
        "evidence": evidence,
    }
