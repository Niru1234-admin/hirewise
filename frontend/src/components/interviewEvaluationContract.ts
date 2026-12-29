// Wire contract for the interviewer evaluation workspace and its draft saves.
import type { Interview } from './InterviewDetails'
import type { Criterion, Question, RubricVersion, Scale, Score, VisibleFollowUps } from './interviewPreparationApi'

export type EvaluationBlocker = 'not_prepared' | 'unavailable' | 'not_invited'
  | 'interview_not_started' | 'incomplete_evaluation' | 'already_submitted'
export type EvaluationEntry = { criterion_id: string; score: Score | null; notes: string }
export type SavedInterviewEvaluation = {
  id: string
  state: 'draft' | 'submitted'
  revision: number
  materials_version_id: string
  rubric_version_id: string
  follow_up_version_id: string | null
  entries: EvaluationEntry[]
  updated_at: string
  submitted_at: string | null
  submitted_by: string | null
}
export type EvaluationMaterials = RubricVersion & {
  id: string
  version: number
  plan_version_id: string
  round_number: number
  approved_at: string
  questions: Question[]
  criteria: Criterion[]
  scale: Scale
}
export type InterviewEvaluationWorkspace = {
  interview: Interview & { candidate_name: string }
  interview_version: number
  assignment_revision: number
  preparation_revision: number
  materials_state: 'ready' | 'not_prepared' | 'unavailable'
  materials: EvaluationMaterials | null
  follow_ups: VisibleFollowUps | null
  evaluation: SavedInterviewEvaluation | null
  permissions: {
    can_save: boolean
    can_submit: boolean
    save_blockers: EvaluationBlocker[]
    submit_blockers: EvaluationBlocker[]
  }
}
export type EvaluationRevisions = {
  expected_interview_version: number
  expected_assignment_revision: number
  expected_preparation_revision: number
  expected_evaluation_revision: number
  materials_version_id: string
}
export type SaveInterviewEvaluation = EvaluationRevisions & { entries: EvaluationEntry[] }
export type SubmitInterviewEvaluation = EvaluationRevisions & { assessment_confirmed: boolean }
export type EvaluationSubmission = {
  interview_id: string
  interview_version: number
  assignment_revision: number
  preparation_revision: number
  evaluation_id: string
  evaluation_revision: number
  materials_version_id: string
  assessment_confirmed: true
  submitted_at: string
  submitted_by: string
}
export type SubmittedEvaluationReview = {
  submission: EvaluationSubmission
  materials: EvaluationMaterials
  follow_ups: VisibleFollowUps | null
  evaluation: SavedInterviewEvaluation
}
export type InterviewEvaluationError = {
  code: string
  message: string
  issues?: { criterion_id?: string; field: string; code: string }[]
}
