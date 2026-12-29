// Phase 2 handoff types. Phase 1 supplies preparation and does not serve these endpoints.
import type { Interview } from './InterviewDetails'
import type { Criterion, Question, RubricVersion, Scale, Score, VisibleFollowUps } from './interviewPreparationApi'

export type EvaluationBlocker = 'not_prepared' | 'unavailable' | 'not_invited'
  | 'interview_not_started' | 'incomplete_evaluation' | 'already_submitted'
export type EvaluationEntry = { criterion_id: string; score: Score | null; notes: string }
export type InterviewEvaluationDraft = {
  id: string
  state: 'draft'
  revision: number
  materials_version_id: string
  rubric_version_id: string
  follow_up_version_id: string | null
  entries: EvaluationEntry[]
  updated_at: string
  submitted_at: null
  submitted_by: null
}
export type InterviewEvaluationWorkspace = {
  interview: Interview & { candidate_name: string }
  interview_version: number
  assignment_revision: number
  preparation_revision: number
  materials_state: 'ready' | 'not_prepared' | 'unavailable'
  materials: (RubricVersion & {
    id: string
    version: number
    plan_version_id: string
    round_number: number
    approved_at: string
    questions: Question[]
    criteria: Criterion[]
    scale: Scale
  }) | null
  follow_ups: VisibleFollowUps | null
  evaluation: InterviewEvaluationDraft | null
  permissions: {
    can_save: boolean
    can_submit: boolean
    save_blockers: EvaluationBlocker[]
    submit_blockers: EvaluationBlocker[]
  }
}
export type SaveInterviewEvaluation = {
  expected_interview_version: number
  expected_assignment_revision: number
  expected_preparation_revision: number
  expected_evaluation_revision: number
  materials_version_id: string
  entries: EvaluationEntry[]
}
export type InterviewEvaluationError = {
  code: string
  message: string
  issues?: { criterion_id?: string; field: string; code: string }[]
}
