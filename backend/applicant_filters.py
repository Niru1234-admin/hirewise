from dataclasses import dataclass
from typing import Annotated
from unicodedata import normalize

from fastapi import Query

from skill_matching import canonical_skill_key, recorded_skill_keys, valid_skill_label


# The applicant queries provide the profile for the application's current upload.
# Select only the skill entries and only when the recruiter requests a skill filter.
CV_NEEDS_REVIEW = """
    (application.status <> 'withdrawn' and (
        application.ai_consent is distinct from 'accepted'
        or coalesce(profile.status = 'needs_review'
             or (profile.status = 'parsed' and not profile.skills_verified), false)
    ))
"""
CURRENT_CV_SKILLS_COLUMN = """
    , case when application.ai_consent = 'accepted' and profile.status = 'parsed' and profile.skills_verified
           then coalesce(profile.recruiter_profile, profile.profile) -> 'skills'
      end as filter_skills
"""


def search_text(value: str) -> str:
    return " ".join(normalize("NFKC", value).casefold().split())


@dataclass(frozen=True)
class ApplicantFilters:
    name: str = ""
    stage: str = ""
    skill: str = ""

    def matches(self, candidate_name: str, stage: str, cv_skills: object) -> bool:
        if self.name and self.name not in search_text(candidate_name):
            return False
        if self.stage and self.stage != stage:
            return False
        if not self.skill:
            return True

        if not isinstance(cv_skills, list) or not valid_skill_label(self.skill):
            return False
        key = canonical_skill_key(self.skill)
        for entry in cv_skills:
            label = entry.get("text") if isinstance(entry, dict) else None
            if isinstance(label, str) and key in recorded_skill_keys(label):
                return True
        return False


def read_applicant_filters(
    q: Annotated[str, Query(max_length=120)] = "",
    stage: Annotated[str, Query(max_length=40)] = "",
    skill: Annotated[str, Query(max_length=100)] = "",
) -> ApplicantFilters:
    return ApplicantFilters(name=search_text(q), stage=search_text(stage), skill=search_text(skill))
