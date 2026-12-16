import { useCallback, useEffect, useId, useRef, useState } from 'react'

type Method = 'GET' | 'POST'
type Priority = 'must_have' | 'nice_to_have'
type DraftSkill = { name: string; priority: Priority; source_excerpt: string }
type DraftResponse =
  | { status: 'drafted'; draft: { id: string; criteria: DraftSkill[] } }
  | { status: 'not_started' | 'description_required' | 'no_skills_found'; draft: null }
type RequestResult =
  | { kind: 'error'; method: Method; message: string }
  | { kind: 'ready'; result: DraftResponse }
type View = { kind: 'loading'; method: Method } | RequestResult

const groups = [
  { priority: 'must_have', heading: 'Must-have skills' },
  { priority: 'nice_to_have', heading: 'Nice-to-have skills' },
] as const

const requestErrors: Partial<Record<number, string>> = {
  401: 'Your session expired. Sign in again.',
  403: 'This account does not have recruiter access.',
  404: 'This vacancy is unavailable to your account.',
  409: 'The vacancy description or draft changed. Reload the draft.',
  422: 'The vacancy description exceeds the 12,000-character limit for drafting.',
}

const buttonClass =
  'rounded-md border px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2'

async function fetchDraft(
  path: string,
  accessToken: string,
  method: Method,
  signal: AbortSignal,
): Promise<RequestResult> {
  const failureMessage = method === 'POST'
    ? 'Could not generate a criteria draft.'
    : 'Could not load the criteria draft.'

  try {
    const response = await fetch(path, {
      method,
      headers: { Authorization: 'Bearer ' + accessToken },
      cache: 'no-store',
      signal,
    })
    if (!response.ok) {
      return {
        kind: 'error',
        method: response.status === 409 ? 'GET' : method,
        message: requestErrors[response.status] ?? failureMessage,
      }
    }

    const result: DraftResponse = await response.json()
    return { kind: 'ready', result }
  } catch {
    return { kind: 'error', method, message: failureMessage }
  }
}

export default function VacancyCriteriaDraft({
  vacancyId,
  accessToken,
}: {
  vacancyId: string
  accessToken: string
}) {
  const titleId = useId()
  const [view, setView] = useState<View>({ kind: 'loading', method: 'GET' })
  const activeRequest = useRef<AbortController | null>(null)
  const path = '/api/staff/recruiter/vacancies/' + encodeURIComponent(vacancyId) + '/criteria-draft'

  const request = useCallback((method: Method) => {
    activeRequest.current?.abort()
    const controller = new AbortController()
    activeRequest.current = controller

    void fetchDraft(path, accessToken, method, controller.signal).then(result => {
      if (activeRequest.current === controller) activeRequest.current = null
      if (!controller.signal.aborted) setView(result)
    })
  }, [path, accessToken])

  useEffect(() => {
    request('GET')
    return () => activeRequest.current?.abort()
  }, [request])

  function startRequest(method: Method) {
    if (activeRequest.current !== null && !activeRequest.current.signal.aborted) return
    setView({ kind: 'loading', method })
    request(method)
  }

  const result = view.kind === 'ready' ? view.result : null
  const draft = result?.status === 'drafted' ? result.draft : null

  return (
    <section aria-labelledby={titleId} className="min-w-0 space-y-3 rounded-md border p-4">
      <h3 id={titleId} className="font-semibold">Draft screening criteria</h3>

      {view.kind === 'loading' && (
        <p role="status">
          {view.method === 'POST' ? 'Drafting skills…' : 'Loading criteria draft…'}
        </p>
      )}
      {view.kind === 'error' && (
        <>
          <p role="alert">{view.message}</p>
          <button type="button" className={buttonClass} onClick={() => startRequest(view.method)}>
            Try again
          </button>
        </>
      )}
      {result?.status === 'description_required' && (
        <p role="status">Add a vacancy description before generating a draft.</p>
      )}
      {result?.status === 'no_skills_found' && (
        <p role="status">No explicitly required or preferred skills were found in this description.</p>
      )}
      {(result?.status === 'not_started' || result?.status === 'no_skills_found') && (
        <button type="button" className={buttonClass} onClick={() => startRequest('POST')}>
          Generate draft
        </button>
      )}
      {draft && (
        <>
          <p role="status" className="text-sm">AI-drafted skills for review.</p>
          <div className="grid gap-4 sm:grid-cols-2">
            {groups.map(({ priority, heading }) => {
              const skills = draft.criteria.filter(skill => skill.priority === priority)
              return (
                <div key={priority}>
                  <h4 className="font-medium">{heading}</h4>
                  {skills.length === 0 ? (
                    <p className="text-sm">None identified.</p>
                  ) : (
                    <ul className="mt-1 list-disc space-y-2 pl-5 text-sm">
                      {skills.map(skill => (
                        <li key={skill.name} className="[overflow-wrap:anywhere]">
                          <p className="font-medium">{skill.name}</p>
                          {skill.source_excerpt.trim().toLowerCase() !== skill.name.trim().toLowerCase() && (
  <p>{skill.source_excerpt}</p>
)}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )
            })}
          </div>
        </>
      )}
    </section>
  )
}
