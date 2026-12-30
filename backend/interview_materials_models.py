"""Wire types and validation for interview preparation."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

REVISION_MAX = 2_147_483_647
PositiveVersion = Annotated[int, Field(strict=True, gt=0, le=REVISION_MAX)]
Revision = Annotated[int, Field(strict=True, ge=0, le=REVISION_MAX)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]
Source = Literal["manual", "ollama"]
Choice = Literal["accepted", "declined"]
INTERVIEW_NOTICE = "interview-preparation-v1"
INTERVIEW_PURPOSE = "personalized_interview_preparation"
SCALE_ID = "interview-0-5-v1"
SCORE_LABELS = (
    "No demonstrated evidence", "Limited", "Developing",
    "Meets expectations", "Exceeds expectations", "Exceptional",
)
SCALE = {
    "id": SCALE_ID,
    "options": [{"value": value, "label": label} for value, label in enumerate(SCORE_LABELS)],
}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=12_000, allow_inf_nan=False)

    @field_validator("*", mode="before")
    @classmethod
    def valid_text(cls, value):
        if isinstance(value, str) and any(
            (ord(char) < 32 and char not in "\n\r\t") or ord(char) == 127 for char in value
        ):
            raise ValueError("Control characters are not supported.")
        return value


class Anchor(Input):
    value: Annotated[int, Field(strict=True, ge=0, le=5)]
    descriptor: Description


class Criterion(Input):
    id: UUID
    label: Label
    description: Description
    anchors: Annotated[list[Anchor], Field(min_length=6, max_length=6)]

    @field_validator("anchors")
    @classmethod
    def all_scores(cls, anchors):
        if [anchor.value for anchor in anchors] != list(range(6)):
            raise ValueError("Provide a descriptor for each score from 0 to 5 in order.")
        return anchors


class Question(Input):
    id: UUID
    text: Text
    criterion_ids: Annotated[list[UUID], Field(min_length=1, max_length=8)]

    @field_validator("criterion_ids")
    @classmethod
    def unique_links(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("A criterion can be linked once per question.")
        return values


Questions = Annotated[list[Question], Field(min_length=1, max_length=20)]
FollowUpQuestions = Annotated[list[Question], Field(min_length=1, max_length=8)]


def validate_questions(questions: list[Question], criterion_ids: set[UUID]) -> None:
    ids = {question.id for question in questions}
    texts = {" ".join(question.text.split()).casefold() for question in questions}
    if len(ids) != len(questions) or len(texts) != len(questions):
        raise ValueError("Questions must be distinct.")
    if any(not set(question.criterion_ids) <= criterion_ids for question in questions):
        raise ValueError("Questions must link to criteria in this rubric.")


class SharedContent(Input):
    questions: Questions
    criteria: Annotated[list[Criterion], Field(min_length=1, max_length=8)]

    @model_validator(mode="after")
    def question_links(self):
        ids = {criterion.id for criterion in self.criteria}
        labels = {" ".join(criterion.label.split()).casefold() for criterion in self.criteria}
        if len(ids) != len(self.criteria) or len(labels) != len(self.criteria):
            raise ValueError("Criteria must be distinct.")
        validate_questions(self.questions, ids)
        if {value for question in self.questions for value in question.criterion_ids} != ids:
            raise ValueError("Link every criterion to at least one shared question.")
        return self


class RevisionRequest(Input):
    expected_revision: Revision


class GenerateMaterials(RevisionRequest):
    job_id: UUID


class GenerationProblem(BaseModel):
    code: str
    message: str


class GenerationJob(BaseModel):
    id: UUID
    status: Literal["running", "succeeded", "failed"]
    draft_revision: int | None = None
    error: GenerationProblem | None = None


class SaveMaterials(SharedContent, RevisionRequest):
    pass


class CopyMaterials(RevisionRequest):
    source_materials_version_id: UUID


class FollowUpRequest(RevisionRequest):
    expected_preparation_revision: Revision
    materials_version_id: UUID


class SaveFollowUps(FollowUpRequest):
    questions: FollowUpQuestions
    start_manual: bool = Field(default=False, strict=True)


class CandidateFact(Input):
    criterion_id: UUID
    status: Literal["demonstrated", "uncertain"]
    text: Description


class CandidateEvidence(Input):
    interview_id: UUID
    application_id: UUID
    facts: Annotated[list[CandidateFact], Field(max_length=6)]


class GenerateFollowUps(FollowUpRequest):
    candidate_evidence: CandidateEvidence | None = None
    job_related_facts: Annotated[list[Description], Field(min_length=1, max_length=6)] | None = None

    @model_validator(mode="after")
    def one_evidence_format(self):
        if (self.candidate_evidence is None) == (self.job_related_facts is None):
            raise ValueError("Provide candidate evidence or a legacy facts list.")
        return self


class ReleaseRequest(Input):
    expected_interview_version: PositiveVersion
    expected_preparation_revision: Revision
    materials_version_id: UUID
    follow_up_version_id: UUID | None = None
    reason: Description | None = None


class ConsentRequest(RevisionRequest):
    choice: Choice
    notice_version: Literal[INTERVIEW_NOTICE]


class Consent(BaseModel):
    choice: Choice | None
    notice_version: str
    recorded_notice_version: str | None
    revision: int
    recorded_at: datetime | None
    screening_ai_allowed: bool


class ScaleOption(BaseModel):
    value: int
    label: str


class Scale(BaseModel):
    id: Literal[SCALE_ID]
    options: list[ScaleOption]


class SavedRound(BaseModel):
    plan_version_id: UUID
    round_number: int
    title: str
    kind: Literal["interview", "practical_assessment"]


class MaterialDraft(SharedContent):
    revision: int
    source: Source
    model: str | None
    copied_from_materials_version_id: UUID | None
    updated_by: UUID
    updated_at: datetime


class MaterialVersionSummary(BaseModel):
    id: UUID
    version: int
    draft_revision: int
    approved_by: UUID
    approved_at: datetime
    rubric_version_id: UUID
    rubric_version: int
    compatibility_group_id: UUID
    compatibility_reason: Literal["initial", "criteria_changed"]
    previous_rubric_version_id: UUID | None


class ApprovedMaterials(MaterialVersionSummary):
    plan_version_id: UUID
    round_number: int
    questions: list[Question]
    criteria: list[Criterion]
    source: Source
    model: str | None
    copied_from_materials_version_id: UUID | None
    scale: Scale


class MaterialsWorkspace(BaseModel):
    round: SavedRound
    scale: Scale
    status: Literal["not_started", "draft", "approved", "needs_approval"]
    draft: MaterialDraft | None
    latest_approval: ApprovedMaterials | None


class MaterialCopySource(BaseModel):
    id: UUID
    version: int
    plan_version: int
    round_number: int
    title: str


class FollowUpContent(BaseModel):
    questions: list[Question] | None
    source: Source
    model: str | None
    consent_revision: int | None
    suppressed: bool


class FollowUpDraft(FollowUpContent):
    revision: int
    updated_by: UUID
    updated_at: datetime


class FollowUpApproval(FollowUpContent):
    id: UUID
    version: int
    draft_revision: int
    approved_by: UUID
    approved_at: datetime


class FollowUpWorkspace(BaseModel):
    draft: FollowUpDraft | None
    latest_approval: FollowUpApproval | None
    versions: list[FollowUpApproval]
    ai_allowed: bool


class ReleasedFollowUps(BaseModel):
    version_id: UUID
    version: int
    questions: list[Question]


class BookingPreparationDetails(BaseModel):
    id: UUID
    application_id: UUID
    interview_version: int
    plan_version: int
    plan_version_id: UUID
    round_number: int
    round_title: str
    round_kind: Literal["interview", "practical_assessment"]
    starts_at: datetime
    status: Literal["scheduled", "invited", "cancelled"]


class MaterialRelease(BaseModel):
    revision: int
    materials_version_id: UUID
    follow_up_version_id: UUID | None
    booking_version: int
    reason: str | None
    released_by: UUID
    released_at: datetime


class BookingPreparation(BaseModel):
    booking: BookingPreparationDetails
    can_release: bool
    preparation_revision: int
    round_materials_status: Literal["not_started", "draft", "approved", "needs_approval"]
    available_materials: ApprovedMaterials | None
    released_materials: ApprovedMaterials | None
    released_follow_ups: ReleasedFollowUps | None
    release: MaterialRelease | None
    release_history: list[MaterialRelease]
