export type RoundKind = 'interview' | 'practical_assessment'

export type InterviewRound = {
  round_number: number
  title: string
  kind: RoundKind
  required: boolean
}

type RoundDetails = Omit<InterviewRound, 'round_number'>

export type InterviewPlan = {
  version: number
  rounds: InterviewRound[]
}

type PlanUpdate = { expected_version: number; rounds: InterviewRound[] }
type RoundField = keyof RoundDetails
type FieldIssue = { index: number; field: RoundField }
type PlanResult =
  | { kind: 'ready'; plan: InterviewPlan }
  | { kind: 'conflict' }
  | { kind: 'error'; message: string; issues?: FieldIssue[] }

const requestErrors: Partial<Record<number, string>> = {
  401: 'Your session expired. Sign in again.',
  403: 'This account does not have recruiter access.',
  404: 'This vacancy is unavailable to your account.',
}

export function roundTitleError(title: string) {
  if (!title) return 'Enter a title for this round.'
  if ([...title].length > 200) return 'Use 200 characters or fewer.'
  if (title.includes('\0')) return 'Remove the null character from this title.'
  return ''
}

export function sameRounds(first: RoundDetails[], second: RoundDetails[]) {
  return first.length === second.length && first.every((round, index) => {
    const other = second[index]
    return round.title === other.title && round.kind === other.kind && round.required === other.required
  })
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isRound(value: unknown, index: number): value is InterviewRound {
  return isRecord(value) && value.round_number === index + 1 &&
    typeof value.title === 'string' && !roundTitleError(value.title.trim()) &&
    (value.kind === 'interview' || value.kind === 'practical_assessment') &&
    typeof value.required === 'boolean'
}

function isPlan(value: unknown): value is InterviewPlan {
  return isRecord(value) && typeof value.version === 'number' &&
    Number.isSafeInteger(value.version) && value.version >= 0 &&
    Array.isArray(value.rounds) && value.rounds.every(isRound) &&
    (value.version > 0 || value.rounds.length === 0)
}

function validationIssues(body: unknown, roundCount: number): FieldIssue[] {
  if (!isRecord(body) || !Array.isArray(body.detail)) return []
  const issues: FieldIssue[] = []
  for (const item of body.detail) {
    if (!isRecord(item) || !Array.isArray(item.loc)) continue
    const [source, path, index, field] = item.loc
    if (source === 'body' && path === 'rounds' && Number.isInteger(index) &&
      index >= 0 && index < roundCount && (field === 'title' || field === 'kind' || field === 'required')) {
      issues.push({ index, field })
    }
  }
  return issues
}

export async function requestInterviewRounds(
  vacancyId: string,
  accessToken: string,
  signal: AbortSignal,
  update?: PlanUpdate,
): Promise<PlanResult> {
  const path = '/api/staff/recruiter/vacancies/' + encodeURIComponent(vacancyId) + '/interview-rounds'
  const failure = update
    ? 'Could not confirm the save. Your edits are still here. Try again.'
    : 'Could not load the interview rounds. Try again.'

  try {
    const response = await fetch(path, {
      method: update ? 'PUT' : 'GET',
      headers: {
        Authorization: 'Bearer ' + accessToken,
        ...(update && { 'Content-Type': 'application/json' }),
      },
      body: update ? JSON.stringify(update) : undefined,
      cache: 'no-store',
      signal,
    })
    if (update && response.status === 409) return { kind: 'conflict' }
    if (update && response.status === 422) {
      const body: unknown = await response.json().catch(() => null)
      return {
        kind: 'error',
        message: 'Check the interview round details and try again.',
        issues: validationIssues(body, update.rounds.length),
      }
    }
    if (!response.ok) return { kind: 'error', message: requestErrors[response.status] ?? failure }

    const plan: unknown = await response.json().catch(() => null)
    if (!isPlan(plan) || (update && (plan.version !== update.expected_version + 1 ||
      !sameRounds(plan.rounds, update.rounds)))) {
      const message = update
        ? 'The server returned an invalid configuration. The save could not be confirmed. Your edits are still here.'
        : 'The server returned an invalid interview round configuration. Try again.'
      return { kind: 'error', message }
    }
    return { kind: 'ready', plan }
  } catch {
    return { kind: 'error', message: failure }
  }
}
