"""Interviewer-safe evaluation requests and responses."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool, StringConstraints

from interview_materials_models import Criterion, Input, PositiveVersion, Question, ReleasedFollowUps, Revision, Scale
from interview_scheduling_models import AssignedInterview

EvaluationBlocker = Literal[
    "not_prepared", "unavailable", "not_invited", "interview_not_started", "incomplete_evaluation", "already_submitted",
]


class EvaluationEntry(Input):
    criterion_id: UUID
    score: Annotated[int, Field(strict=True, ge=0, le=5)] | None
    notes: Annotated[str, StringConstraints(strict=True, max_length=2000)]


class EvaluationRevisions(Input):
    expected_interview_version: PositiveVersion
    expected_assignment_revision: PositiveVersion
    expected_preparation_revision: Revision
    expected_evaluation_revision: Revision
    materials_version_id: UUID


class SaveInterviewEvaluation(EvaluationRevisions):
    entries: Annotated[list[EvaluationEntry], Field(min_length=1, max_length=8)]


class SubmitInterviewEvaluation(EvaluationRevisions):
    assessment_confirmed: StrictBool


class EvaluationSubmission(BaseModel):
    interview_id: UUID
    interview_version: int
    assignment_revision: int
    preparation_revision: int
    evaluation_id: UUID
    evaluation_revision: int
    materials_version_id: UUID
    assessment_confirmed: Literal[True]
    submitted_at: datetime
    submitted_by: UUID


class EvaluationMaterials(BaseModel):
    id: UUID
    version: int
    plan_version_id: UUID
    round_number: int
    approved_at: datetime
    rubric_version_id: UUID
    rubric_version: int
    compatibility_group_id: UUID
    compatibility_reason: Literal["initial", "criteria_changed"]
    previous_rubric_version_id: UUID | None
    questions: list[Question]
    criteria: list[Criterion]
    scale: Scale


class SavedEvaluation(BaseModel):
    id: UUID
    state: Literal["draft", "submitted"] = "draft"
    revision: int
    materials_version_id: UUID
    rubric_version_id: UUID
    follow_up_version_id: UUID | None
    entries: list[EvaluationEntry]
    updated_at: datetime
    submitted_at: datetime | None = None
    submitted_by: UUID | None = None


class EvaluationPermissions(BaseModel):
    can_save: bool
    can_submit: bool = False
    save_blockers: list[EvaluationBlocker]
    submit_blockers: list[EvaluationBlocker]


class InterviewEvaluationWorkspace(BaseModel):
    interview: AssignedInterview
    interview_version: int
    assignment_revision: int
    preparation_revision: int
    materials_state: Literal["ready", "not_prepared", "unavailable"]
    materials: EvaluationMaterials | None
    follow_ups: ReleasedFollowUps | None
    evaluation: SavedEvaluation | None
    permissions: EvaluationPermissions


class SubmittedEvaluationReview(BaseModel):
    submission: EvaluationSubmission
    materials: EvaluationMaterials
    follow_ups: ReleasedFollowUps | None
    evaluation: SavedEvaluation
