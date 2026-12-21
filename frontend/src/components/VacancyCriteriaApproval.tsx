import { useCallback, useEffect, useId, useRef, useState } from 'react'
import type { CriteriaDraft, RevisionedCriteriaDraft } from './VacancyCriteriaEditor'

type DraftReference = Pick<RevisionedCriteriaDraft, 'id' | 'revision'>
type ApprovalRequest = { draft_id: string; expected_revision: number }
type Version = { version: number; approved_at: string }
type ApprovalResponse =
  | { status: 'not_approved'; current_draft: DraftReference | null; approval: null }
  | { status: 'approved' | 'needs_approval'; current_draft: DraftReference | null; approval: Version }
type Method = 'GET' | 'POST'
type RequestResult =
  | { kind: 'error'; method: Method; message: string; status?: number }
  | { kind: 'conflict' }
  | { kind: 'ready'; method: Method; data: ApprovalResponse }
type View = { kind: 'loading'; method: Method } | RequestResult

const buttonClass =
  'rounded-md border px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2'
const errors: Partial<Record<number, string>> = {
  401: 'Your session expired. Sign in again.',
  403: 'This account does not have recruiter access.',
  404: 'This vacancy is unavailable to your account.',
  422: 'Check that the draft has distinct job-related skills, without duplicate aliases or personal attributes.',
  503: 'Criteria approval is temporarily unavailable.',
}
const approvalDate = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'Asia/Colombo',
})

async function fetchApproval(
  path: string,
  accessToken: string,
  signal: AbortSignal,
  payload?: ApprovalRequest,
): Promise<RequestResult> {
  const method = payload ? 'POST' : 'GET'
  const fallback = payload ? 'Could not approve the criteria.' : 'Could not load criteria approval.'
  const headers: Record<string, string> = { Authorization: 'Bearer ' + accessToken }
  if (payload) headers['Content-Type'] = 'application/json'

  try {
    const response = await fetch(path, {
      method,
      headers,
      body: payload ? JSON.stringify(payload) : undefined,
      cache: 'no-store',
      signal,
    })
    if (response.status === 409) return { kind: 'conflict' }
    if (!response.ok) {
      return { kind: 'error', method, status: response.status, message: errors[response.status] ?? fallback }
    }
    const data: ApprovalResponse = await response.json()
    return { kind: 'ready', method, data }
  } catch {
    return { kind: 'error', method, message: fallback }
  }
}

export default function VacancyCriteriaApproval({
  path,
  draft,
  accessToken,
  onReloadDraft,
  onCriteriaChanged,
}: {
  path: string
  draft: Pick<CriteriaDraft, 'id' | 'revision'> | null
  accessToken: string
  onReloadDraft: () => void
  onCriteriaChanged?: () => void
}) {
  const id = useId()
  const heading = useRef<HTMLHeadingElement>(null)
  const activeRequest = useRef<AbortController | null>(null)
  const [view, setView] = useState<View>({ kind: 'loading', method: 'GET' })

  const request = useCallback((payload?: ApprovalRequest) => {
    const controller = new AbortController()
    activeRequest.current = controller

    void fetchApproval(path, accessToken, controller.signal, payload).then(result => {
      if (activeRequest.current === controller) activeRequest.current = null
      if (controller.signal.aborted) return
      setView(result)
      if (payload && result.kind === 'ready') onCriteriaChanged?.()
    })
  }, [path, accessToken, onCriteriaChanged])

  useEffect(() => {
    void request()
    return () => activeRequest.current?.abort()
  }, [request])

  const data = view.kind === 'ready' ? view.data : null
  const version = data?.approval
  const draftChanged = data !== null && (
    data.current_draft?.id !== draft?.id || data.current_draft?.revision !== draft?.revision
  )
  const reload = view.kind === 'conflict' || draftChanged

  useEffect(() => {
    if (view.kind === 'ready' && view.method === 'POST' && data?.status === 'approved' && !reload) {
      heading.current?.focus()
    }
  }, [view, data, reload])

  function start(method: Method) {
    if (activeRequest.current) return
    const payload = method === 'POST' && draft && typeof draft.revision === 'number'
      ? { draft_id: draft.id, expected_revision: draft.revision }
      : undefined
    if (method === 'POST' && !payload) return
    setView({ kind: 'loading', method })
    void request(payload)
  }

  if (data?.status === 'not_approved' && !draft && !reload) return null

  return (
    <section aria-labelledby={id} className="space-y-2 border-t pt-3">
      <h4 id={id} ref={heading} tabIndex={-1} className="font-medium">Criteria approval</h4>
      {view.kind === 'loading' && (
        <p role="status" className="text-sm">
          {view.method === 'POST' ? 'Approving criteria…' : 'Loading approval…'}
        </p>
      )}
      {view.kind === 'error' && (
        <>
          <p role="alert" className="text-sm">{view.message}</p>
          {view.status === 422 ? (
            <button type="button" className={buttonClass} onClick={onReloadDraft}>Reload draft</button>
          ) : (
            <button type="button" className={buttonClass} onClick={() => start(view.method)}>Try again</button>
          )}
        </>
      )}
      {reload && (
        <>
          <p role="alert" className="text-sm">The saved draft changed. Reload it before approving.</p>
          <button type="button" className={buttonClass} onClick={onReloadDraft}>Reload draft</button>
        </>
      )}
      {data && !reload && (
        <>
          {version && (
            <p role="status" className="text-sm">
              {data.status === 'approved' ? 'Approved version ' : 'Latest approval was version '}
              {version.version} on{' '}
              <time dateTime={version.approved_at}>
                {approvalDate.format(new Date(version.approved_at))}
              </time>{' '}
              (Sri Lanka time).
            </p>
          )}
          {data.status === 'needs_approval' && (
            <p className="text-sm">
              {draft ? 'Approve the current draft for CV matching.' : 'Generate and approve a draft for this description.'}
            </p>
          )}
          {data.status !== 'approved' && typeof draft?.revision === 'number' && (
            <button
              type="button"
              className={buttonClass + ' bg-slate-900 text-white'}
              onClick={() => start('POST')}
            >
              Approve criteria
            </button>
          )}
        </>
      )}
    </section>
  )
}
