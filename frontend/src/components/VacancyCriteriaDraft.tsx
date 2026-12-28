import { useCallback, useEffect, useId, useRef, useState } from 'react'
import VacancyCriteriaApproval from './VacancyCriteriaApproval'
import VacancyCriteriaEditor, {
  type CriteriaDraft,
  type RevisionedCriteriaDraft,
} from './VacancyCriteriaEditor'

type Method = 'GET' | 'POST'
type DraftResponse =
  | { status: 'drafted'; draft: CriteriaDraft }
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

function hasRevision(draft: CriteriaDraft | null): draft is RevisionedCriteriaDraft {
  const revision = draft?.revision
  return typeof revision === 'number' && Number.isInteger(revision) && revision > 0
}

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
  onCriteriaChanged,
}: {
  vacancyId: string
  accessToken: string
  onCriteriaChanged?: () => void
}) {
  const titleId = useId()
  const [view, setView] = useState<View>({ kind: 'loading', method: 'GET' })
  const [editing, setEditing] = useState(false)
  const [showSaved, setShowSaved] = useState(false)
  const editButton = useRef<HTMLButtonElement>(null)
  const restoreFocus = useRef(false)
  const activeRequest = useRef<AbortController | null>(null)
  const vacancyPath = '/api/staff/recruiter/vacancies/' + encodeURIComponent(vacancyId)
  const path = vacancyPath + '/criteria-draft'

  const request = useCallback((method: Method) => {
    activeRequest.current?.abort()
    const controller = new AbortController()
    activeRequest.current = controller

    void fetchDraft(path, accessToken, method, controller.signal).then(result => {
      if (activeRequest.current === controller) activeRequest.current = null
      if (controller.signal.aborted) return
      setView(result)
      if (method === 'POST' && result.kind === 'ready') onCriteriaChanged?.()
    })
  }, [path, accessToken, onCriteriaChanged])

  useEffect(() => {
    request('GET')
    return () => activeRequest.current?.abort()
  }, [request])

  function startRequest(method: Method) {
    if (activeRequest.current !== null && !activeRequest.current.signal.aborted) return
    setView({ kind: 'loading', method })
    request(method)
  }

  function finishEditing(saved?: CriteriaDraft) {
    if (saved) {
      activeRequest.current?.abort()
      setView({ kind: 'ready', result: { status: 'drafted', draft: saved } })
      onCriteriaChanged?.()
    }
    restoreFocus.current = true
    setShowSaved(Boolean(saved))
    setEditing(false)
  }

  function reloadDraft() {
    setEditing(false)
    setShowSaved(false)
    setView({ kind: 'loading', method: 'GET' })
    request('GET')
  }

  useEffect(() => {
    if (!editing && restoreFocus.current) {
      restoreFocus.current = false
      editButton.current?.focus()
    }
  }, [editing])

  const result = view.kind === 'ready' ? view.result : null
  const draft = result?.status === 'drafted' ? result.draft : null
  const editableDraft = hasRevision(draft) ? draft : null
  const showEditor = editing

  return (
    <section aria-labelledby={titleId} className="staff-workflow-card min-w-0 space-y-3">
      <h3 id={titleId} className="font-semibold">Draft screening criteria</h3>

      {result?.status === 'not_started' && <p>Create criteria manually or generate a draft from the job description.</p>}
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
      {!draft && !showEditor && (view.kind === 'ready' || (view.kind === 'error' && view.method === 'POST')) && (
        <button type="button" className={buttonClass} onClick={() => setEditing(true)}>
          Create criteria manually
        </button>
      )}
      {showEditor && (
        <VacancyCriteriaEditor
          draft={editableDraft}
          path={path}
          accessToken={accessToken}
          onSave={finishEditing}
          onCancel={() => finishEditing()}
          onReload={reloadDraft}
        />
      )}
      {draft && !showEditor && (
        <>
          <p role="status" className="text-sm">
            {showSaved ? 'Draft changes saved.' : draft.edited ? 'Recruiter-edited draft.' : 'Draft skills for review.'}
            {editableDraft && ` Revision ${editableDraft.revision}.`}
          </p>
          <div className="staff-criteria-groups">
            {groups.map(({ priority, heading }) => {
              const skills = draft.criteria.filter(skill => skill.priority === priority)
              return (
                <div key={priority}>
                  <h4 className="font-medium">{heading}</h4>
                  {skills.length === 0 ? (
                    <p className="text-sm">None identified.</p>
                  ) : (
                    <ul className="text-sm">
                      {skills.map(skill => (
                        <li key={skill.name} className="[overflow-wrap:anywhere]">
                          <p className="font-medium">{skill.name}
                            {skill.weight_bps != null && ' (' + (skill.weight_bps / 100).toFixed(2) + '%)'}
                          </p>
                          {skill.source_excerpt.trim() &&
                            skill.source_excerpt.trim().toLowerCase() !== skill.name.trim().toLowerCase() && (
                              <details><summary>View source</summary><p>{skill.source_excerpt}</p></details>
                            )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )
            })}
          </div>
          {editableDraft && (
            <button
              type="button"
              className={buttonClass}
              ref={editButton}
              onClick={() => {
                setShowSaved(false)
                setEditing(true)
              }}
            >
              Edit draft
            </button>
          )}
        </>
      )}
      {result && !editing && (
        <VacancyCriteriaApproval
          key={vacancyPath + ':' + (draft ? draft.id + ':' + draft.revision : 'no-draft')}
          path={vacancyPath + '/criteria-approval'}
          draft={draft}
          accessToken={accessToken}
          onReloadDraft={reloadDraft}
          onCriteriaChanged={onCriteriaChanged}
        />
      )}
    </section>
  )
}
