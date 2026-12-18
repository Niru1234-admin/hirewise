import { type FormEvent, useEffect, useRef, useState } from 'react'
import RecruiterApplicants from './RecruiterApplicants'

const endpoint = '/api/staff/recruiter/vacancy-management'
const fieldClass = 'mt-1 w-full rounded-md border px-3 py-2'
const buttonClass = 'rounded-md border px-3 py-2 focus-visible:outline-2 disabled:opacity-60'

type Vacancy = {
  id: string
  title: string
  description: string
  status: 'draft' | 'published' | 'closed'
  closes_at: string
}
type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; rows: Vacancy[]; loadedAt: number }
type Editor = { kind: 'new' } | { kind: 'edit'; vacancy: Vacancy }
type LifecycleAction = { kind: 'publish' | 'close'; vacancy: Vacancy }

const expiredDraftMessage = 'Edit the draft and choose a future application deadline before publishing.'
const uncertainActionMessage = 'Could not confirm the change. Check the refreshed vacancy status before retrying.'

const deadlineFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Colombo', dateStyle: 'medium', timeStyle: 'short',
})
const inputDateFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Colombo', year: 'numeric', month: '2-digit',
  day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

function localDeadline(value: string) {
  const parts = inputDateFormat.formatToParts(new Date(value))
  const part = (name: Intl.DateTimeFormatPartTypes) => parts.find(p => p.type === name)?.value
  return `${part('year')}-${part('month')}-${part('day')}T${part('hour')}:${part('minute')}`
}

async function responseError(
  response: Response,
  conflictMessage = 'This vacancy changed. Cancel and refresh before editing again.',
) {
  if (response.status === 401 || response.status === 403) {
    return 'You do not have permission to manage vacancies. Sign in as a recruiter.'
  }
  if (response.status === 404) return 'This vacancy is no longer available to your account.'
  if (response.status === 409 || response.status === 422) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null
    if (typeof body?.detail === 'string') return body.detail
    if (response.status === 409) return conflictMessage
    return 'Check the title, description and future application deadline.'
  }
  return 'Could not load or save vacancies. Try again.'
}

function RecruiterVacancies({
  accessToken, onBusyChange,
}: { accessToken: string; onBusyChange: (busy: boolean) => void }) {
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [refresh, setRefresh] = useState(0)
  const [editor, setEditor] = useState<Editor | null>(null)
  const [action, setAction] = useState<LifecycleAction | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const pending = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const response = await fetch(endpoint, {
          headers: { Authorization: `Bearer ${accessToken}` },
          cache: 'no-store', signal: controller.signal,
        })
        if (!response.ok) {
          const message = await responseError(response)
          if (!controller.signal.aborted) setState({ kind: 'error', message })
          return
        }
        const rows = await response.json() as Vacancy[]
        if (!controller.signal.aborted) setState({ kind: 'ready', rows, loadedAt: Date.now() })
      } catch {
        if (!controller.signal.aborted) {
          setState({ kind: 'error', message: 'Could not load vacancies. Try again.' })
        }
      }
    }
    void load()
    return () => controller.abort()
  }, [accessToken, refresh])

  function reload() {
    setState({ kind: 'loading' })
    setRefresh(current => current + 1)
  }

  function start(next: Editor) {
    if (pending.current || action) return
    setNotice('')
    setError('')
    setEditor(next)
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current || !editor) return
    const form = new FormData(event.currentTarget)
    const title = String(form.get('title') ?? '').trim()
    const description = String(form.get('description') ?? '').trim()
    const local = String(form.get('deadline') ?? '')
    const old = editor.kind === 'edit' ? editor.vacancy : null

    setError('')
    if (!title || !description || !local) {
      setError('Enter a title, description and application deadline.')
      return
    }
    if ([...title].length > 200 || [...description].length > 12000) {
      setError('Use up to 200 characters for the title and 12,000 for the description.')
      return
    }

    // Interpret the input in Sri Lanka time and keep the server's full precision for unchanged deadlines.
    const originalDeadline = old && localDeadline(old.closes_at) === local ? old.closes_at : null
    const deadline = new Date(originalDeadline ?? `${local}:00+05:30`)
    if (!Number.isFinite(deadline.getTime()) || deadline.getTime() <= Date.now()) {
      setError('Choose an application deadline in the future.')
      return
    }
    const fields = { title, description, closes_at: originalDeadline ?? deadline.toISOString() }
    const body = old ? {
      ...fields,
      expected: { title: old.title, description: old.description, closes_at: old.closes_at },
    } : fields

    pending.current = true
    setBusy(true)
    onBusyChange(true)
    try {
      const response = await fetch(old ? `${endpoint}/${encodeURIComponent(old.id)}` : endpoint, {
        method: old ? 'PATCH' : 'POST',
        headers: {
          Authorization: `Bearer ${accessToken}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(body),
        cache: 'no-store',
      })
      if (!response.ok) {
        setError(await responseError(response))
        return
      }
      const vacancy = await response.json() as Vacancy
      setNotice(old ? `Saved draft: ${vacancy.title}.` : `Created draft: ${vacancy.title}.`)
      setEditor(null)
      reload()
    } catch {
      setError('Could not confirm the save. Reload vacancies before retrying.')
    } finally {
      pending.current = false
      setBusy(false)
      onBusyChange(false)
    }
  }

  function chooseAction(kind: LifecycleAction['kind'], vacancy: Vacancy) {
    if (pending.current || editor || action) return
    setNotice('')
    setError('')
    if (kind === 'publish' && Date.parse(vacancy.closes_at) <= Date.now()) {
      setError(expiredDraftMessage)
      return
    }
    setAction({ kind, vacancy })
  }

  async function confirmAction() {
    if (!action || pending.current) return
    const { kind, vacancy } = action
    // The deadline may have passed while the confirmation was open.
    if (kind === 'publish' && Date.parse(vacancy.closes_at) <= Date.now()) {
      setAction(null)
      setError(expiredDraftMessage)
      return
    }

    pending.current = true
    setBusy(true)
    onBusyChange(true)
    try {
      const response = await fetch(`${endpoint}/${encodeURIComponent(vacancy.id)}/${kind}`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${accessToken}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          expected: { title: vacancy.title, description: vacancy.description, closes_at: vacancy.closes_at },
        }),
        cache: 'no-store',
      })
      if (response.status >= 500) {
        setError(uncertainActionMessage)
      } else if (!response.ok) {
        setError(await responseError(response, 'This vacancy changed. Check the refreshed vacancy before trying again.'))
      } else {
        const saved = await response.json() as Vacancy
        setNotice(kind === 'publish' ? `Published vacancy: ${saved.title}.` : `Closed vacancy: ${saved.title}.`)
      }
    } catch {
      setError(uncertainActionMessage)
    } finally {
      setAction(null)
      reload()
      pending.current = false
      setBusy(false)
      onBusyChange(false)
    }
  }

  const original = editor?.kind === 'edit' ? editor.vacancy : null

  return (
    <section className="min-w-0 space-y-4" aria-labelledby="vacancy-management-heading">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="vacancy-management-heading" className="text-lg font-semibold">Manage vacancies</h2>
        <button type="button" className={buttonClass}
          disabled={busy || editor !== null || action !== null || state.kind !== 'ready'}
          onClick={() => start({ kind: 'new' })}>
          Create vacancy
        </button>
      </div>
      {notice && <p role="status">{notice}</p>}
      {!editor && error && <p role="alert" className="text-red-700">{error}</p>}
      {editor ? (
        <form key={original?.id ?? 'new'} className="space-y-3 rounded-md border p-4" noValidate onSubmit={save}>
          <h3 className="font-semibold">{original ? 'Edit draft vacancy' : 'Create draft vacancy'}</h3>
          <p className="text-sm">Drafts are not visible in candidate openings.</p>
          <label className="block">
            Job title
            <input name="title" required className={fieldClass}
              defaultValue={original?.title ?? ''} disabled={busy} />
          </label>
          <label className="block">
            Job description
            <textarea name="description" required rows={6}
              className={fieldClass} defaultValue={original?.description ?? ''} disabled={busy} />
          </label>
          <label className="block">
            Application deadline (Sri Lanka time)
            <input type="datetime-local" name="deadline" step={60} required
              className={fieldClass} defaultValue={original ? localDeadline(original.closes_at) : ''}
              disabled={busy} />
          </label>
          {error && <p role="alert" className="text-red-700">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <button type="submit" className={buttonClass} disabled={busy}>
              {busy ? 'Saving…' : original ? 'Save draft changes' : 'Save draft'}
            </button>
            <button type="button" className={buttonClass} disabled={busy} onClick={() => {
              setEditor(null)
              setError('')
              reload()
            }}>Cancel</button>
          </div>
        </form>
      ) : state.kind === 'loading' ? (
        <p role="status">Loading vacancies…</p>
      ) : state.kind === 'error' ? (
        <div className="space-y-2">
          <p role="alert">{state.message}</p>
          <button type="button" className={buttonClass} onClick={reload}>Try again</button>
        </div>
      ) : (
        <div className="space-y-2">
          <button type="button" className={buttonClass} disabled={busy || action !== null} onClick={() => {
            setError('')
            setNotice('')
            reload()
          }}>Refresh vacancies</button>
          {state.rows.length === 0 ? <p role="status">No vacancies assigned yet.</p> : (
            <ul className="space-y-2">
              {state.rows.map(vacancy => (
                <li key={vacancy.id} className="rounded-md border p-3 space-y-2">
                  <div className="flex flex-wrap justify-between gap-2">
                    <strong>{vacancy.title}</strong>
                    <span className="capitalize">{vacancy.status}</span>
                  </div>
                  <p className="text-sm">Deadline: {deadlineFormat.format(new Date(vacancy.closes_at))} (Sri Lanka time)</p>
                  <details>
                    <summary>Job description</summary>
                    <p className="whitespace-pre-wrap break-words mt-2">{vacancy.description}</p>
                  </details>
                  {vacancy.status !== 'closed' && Date.parse(vacancy.closes_at) <= state.loadedAt && (
                    <p className="text-sm">Deadline passed. Applications are unavailable.</p>
                  )}
                  {vacancy.status === 'draft' && (
                    <div className="flex flex-wrap gap-2">
                      <button type="button" className={buttonClass} disabled={busy || action !== null}
                        onClick={() => start({ kind: 'edit', vacancy })}>Edit draft</button>
                      <button type="button" className={buttonClass} disabled={busy || action !== null}
                        onClick={() => chooseAction('publish', vacancy)}>Publish vacancy</button>
                    </div>
                  )}
                  {vacancy.status === 'published' && (
                    <button type="button" className={buttonClass} disabled={busy || action !== null}
                      onClick={() => chooseAction('close', vacancy)}>Close vacancy</button>
                  )}
                  {action?.vacancy.id === vacancy.id && (
                    <div role="group" aria-label={action.kind === 'publish' ? 'Confirm publication' : 'Confirm closure'}
                      className="space-y-2 rounded-md border p-3">
                      <p>{action.kind === 'publish'
                        ? 'Publish this vacancy? Candidates can apply while it is open and before the deadline.'
                        : 'Close this vacancy? New applications will stop. Existing applications are retained.'}</p>
                      <div className="flex flex-wrap gap-2">
                        <button type="button" className={buttonClass} disabled={busy} onClick={() => void confirmAction()}>
                          {busy ? 'Saving…' : action.kind === 'publish' ? 'Confirm publish' : 'Confirm close'}
                        </button>
                        <button type="button" className={buttonClass} disabled={busy}
                          onClick={() => setAction(null)}>Cancel</button>
                      </div>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}

// This wrapper preserves the existing recruiter applicant-review component.
// Switching back mounts it afresh so it reloads the assigned vacancy list.
export default function RecruiterVacancyWorkspace({ accessToken }: { accessToken: string }) {
  const [view, setView] = useState<'applicants' | 'vacancies'>('applicants')
  const [saving, setSaving] = useState(false)
  return (
    <div className="min-w-0 space-y-4">
      <nav aria-label="Recruiter workspace" className="flex flex-wrap gap-2">
        <button type="button" className={buttonClass}
          aria-pressed={view === 'applicants'} disabled={saving}
          onClick={() => setView('applicants')}>Review applicants</button>
        <button type="button" className={buttonClass}
          aria-pressed={view === 'vacancies'} disabled={saving}
          onClick={() => setView('vacancies')}>Manage vacancies</button>
      </nav>
      {view === 'applicants' ? <RecruiterApplicants accessToken={accessToken} />
        : <RecruiterVacancies accessToken={accessToken} onBusyChange={setSaving} />}
    </div>
  )
}
