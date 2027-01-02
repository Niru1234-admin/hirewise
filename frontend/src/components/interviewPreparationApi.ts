export type Score = 0 | 1 | 2 | 3 | 4 | 5
export type Scale = { id: 'interview-0-5-v1'; options: { value: Score; label: string }[] }
export type Question = { id: string; text: string; criterion_ids: string[] }
export type Criterion = {
  id: string
  label: string
  description: string
  anchors: { value: Score; descriptor: string }[]
}
export type Content = { questions: Question[]; criteria: Criterion[] }
export const newQuestion = (criteria: Criterion[]): Question => ({
  id: crypto.randomUUID(), text: '', criterion_ids: criteria.length ? [criteria[0].id] : [],
})
export type Source = 'manual' | 'ollama'
export type MaterialsStatus = 'not_started' | 'draft' | 'approved' | 'needs_approval'
export type RubricVersion = {
  rubric_version_id: string
  rubric_version: number
  compatibility_group_id: string
  compatibility_reason: 'initial' | 'criteria_changed'
  previous_rubric_version_id: string | null
}
export type VersionSummary = RubricVersion & {
  id: string
  version: number
  draft_revision: number
  approved_by: string
  approved_at: string
}
export type MaterialsCopySource = {
  id: string
  version: number
  plan_version: number
  round_number: number
  title: string
}
export type ApprovedMaterials = Content & VersionSummary & {
  plan_version_id: string
  round_number: number
  source: Source
  model: string | null
  scale: Scale
}
export type MaterialsWorkspace = {
  status: MaterialsStatus
  scale: Scale
  round: { plan_version_id: string; round_number: number; title: string }
  draft: (Content & { revision: number; source: Source; model: string | null }) | null
  latest_approval: ApprovedMaterials | null
}
export type GenerationJob = {
  id: string
  status: 'running' | 'succeeded' | 'failed'
  draft_revision: number | null
  error: { code: string; message: string } | null
}
export type Release = {
  revision: number
  materials_version_id: string
  follow_up_version_id: string | null
  booking_version: number
  reason: string | null
  released_by: string
  released_at: string
}
export type VisibleFollowUps = { version_id: string; version: number; questions: Question[] }
export type BookingPreparation = {
  booking: { id: string; application_id: string; starts_at: string; interview_version: number; plan_version: number; round_number: number }
  can_release: boolean
  preparation_revision: number
  round_materials_status: MaterialsStatus
  available_materials: ApprovedMaterials | null
  released_materials: ApprovedMaterials | null
  released_follow_ups: VisibleFollowUps | null
  release: Release | null
  release_history: Release[]
}
type FollowUpContent = {
  questions: Question[] | null
  source: Source
  suppressed: boolean
}
type FollowUpApproval = FollowUpContent & {
  id: string
  version: number
  draft_revision: number
  approved_at: string
}
export type FollowUpWorkspace = {
  draft: (FollowUpContent & { revision: number }) | null
  latest_approval: FollowUpApproval | null
  versions: FollowUpApproval[]
  ai_allowed: boolean
}
export type ConsentChoice = 'accepted' | 'declined'
export type InterviewConsent = {
  choice: ConsentChoice | null
  notice_version: string
  recorded_notice_version: string | null
  revision: number
  screening_ai_allowed: boolean
  recorded_at: string | null
}

export const materialsPath = (vacancyId: string, planVersion: number, roundNumber: number) =>
  '/api/staff/recruiter/vacancies/' + encodeURIComponent(vacancyId)
  + '/interview-plans/' + planVersion + '/rounds/' + roundNumber + '/materials'

export class PreparationError extends Error {
  readonly code: string
  readonly status?: number

  constructor(message: string, code: string, status?: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

export async function preparationRequest<T>(
  path: string, token: string, method: 'GET' | 'POST' | 'PUT', body?: object, signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(path, {
    method, cache: 'no-store', signal,
    headers: { Authorization: 'Bearer ' + token, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) {
    const error = await response.json().catch(() => null) as { code?: unknown; message?: unknown } | null
    throw new PreparationError(
      typeof error?.message === 'string' ? error.message : 'Couldn’t complete the preparation request. Try again.',
      typeof error?.code === 'string' ? error.code : 'request_failed',
      response.status,
    )
  }
  return await response.json() as T
}
