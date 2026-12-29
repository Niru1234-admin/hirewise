import type {
  InterviewEvaluationError, InterviewEvaluationWorkspace, SaveInterviewEvaluation,
} from './interviewEvaluationContract'
import type { Criterion, Scale } from './interviewPreparationApi'

const at = '2026-12-28T09:00:00Z'
const rubricId = '00000000-0000-4000-8000-000000000001'
const materialsId = '00000000-0000-4000-8000-000000000002'
const criterionId = '00000000-0000-4000-8000-000000000003'
const secondCriterionId = '00000000-0000-4000-8000-000000000004'
const scale: Scale = { id: 'interview-0-5-v1', options: [
  { value: 0, label: 'No demonstrated evidence' }, { value: 1, label: 'Limited' },
  { value: 2, label: 'Developing' }, { value: 3, label: 'Meets expectations' },
  { value: 4, label: 'Exceeds expectations' }, { value: 5, label: 'Exceptional' },
] }
const criterion: Criterion = {
  id: criterionId, label: 'Diagnosing faults', description: 'Explains how to isolate a fault using observations.',
  anchors: scale.options.map(({ value, label }) => ({ value, descriptor: label })),
}

export const readyEvaluationFixture: InterviewEvaluationWorkspace = {
  interview: {
    id: '00000000-0000-4000-8000-000000000005', vacancy_title: 'Example engineer', round_number: 1,
    round_title: 'Technical interview', round_kind: 'interview', starts_at: at, ends_at: '2026-12-28T10:00:00Z',
    status: 'invited', candidate_name: 'Synthetic Candidate', meeting_url: null, location: 'Room 1',
    cancellation_reason: null,
  },
  interview_version: 2, assignment_revision: 1, preparation_revision: 1, materials_state: 'ready',
  materials: {
    id: materialsId, version: 1, round_number: 1, plan_version_id: '00000000-0000-4000-8000-000000000006',
    approved_at: at, rubric_version_id: rubricId, rubric_version: 1,
    compatibility_group_id: '00000000-0000-4000-8000-000000000007',
    compatibility_reason: 'initial', previous_rubric_version_id: null, scale,
    questions: [
      {
        id: '00000000-0000-4000-8000-000000000008', text: 'How would you investigate this fault?',
        criterion_ids: [criterionId, secondCriterionId],
      },
    ],
    criteria: [criterion, { ...criterion, id: secondCriterionId, label: 'Explaining choices' }],
  },
  follow_ups: null, evaluation: null,
  permissions: { can_save: true, can_submit: false, save_blockers: [], submit_blockers: ['incomplete_evaluation'] },
}

export const pendingEvaluationFixture: InterviewEvaluationWorkspace = {
  ...readyEvaluationFixture, materials_state: 'not_prepared', materials: null, preparation_revision: 0,
  permissions: { can_save: false, can_submit: false, save_blockers: ['not_prepared'], submit_blockers: ['not_prepared'] },
}

export const unavailableEvaluationFixture: InterviewEvaluationWorkspace = {
  ...readyEvaluationFixture, materials_state: 'unavailable', materials: null,
  interview: { ...readyEvaluationFixture.interview, status: 'cancelled', location: null, cancellation_reason: 'Cancelled' },
  permissions: { can_save: false, can_submit: false, save_blockers: ['unavailable'], submit_blockers: ['unavailable'] },
}

export const saveEvaluationFixture: SaveInterviewEvaluation = {
  expected_interview_version: 2, expected_assignment_revision: 1, expected_preparation_revision: 1,
  expected_evaluation_revision: 0, materials_version_id: materialsId,
  entries: [
    { criterion_id: criterionId, score: 0, notes: 'After two prompts, the candidate did not offer a diagnostic step.' },
    { criterion_id: secondCriterionId, score: null, notes: '' },
  ],
}

export const partialEvaluationFixture: InterviewEvaluationWorkspace = {
  ...readyEvaluationFixture,
  evaluation: {
    id: '00000000-0000-4000-8000-000000000009', state: 'draft', revision: 1,
    materials_version_id: materialsId, rubric_version_id: rubricId, follow_up_version_id: null,
    entries: saveEvaluationFixture.entries, updated_at: at, submitted_at: null, submitted_by: null,
  },
}

export const staleEvaluationFixture: InterviewEvaluationError = {
  code: 'stale_evaluation', message: 'The evaluation has changed. Reload before saving.',
}
