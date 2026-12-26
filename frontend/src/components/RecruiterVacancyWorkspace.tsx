import { type FormEvent, useEffect, useRef, useState } from 'react'
import RecruiterApplicants from './RecruiterApplicants'
import VacancyCriteriaDraft from './VacancyCriteriaDraft'
import VacancyInterviewRounds, { type InterviewRoundsEditorHandle } from './VacancyInterviewRounds'
import StaffPortalLayout, { StaffBack, StaffBadge, StaffHeading, StaffTable, type StaffSection, type StaffWorkspaceProps } from './StaffPortalLayout'

const endpoint = '/api/staff/recruiter/vacancy-management'
const sections = ['dashboard', 'vacancies', 'applicants'] as const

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
const vacancyTabs = [
  { id: 'overview', label: 'Overview' },
  { id: 'criteria', label: 'Screening criteria' },
  { id: 'rounds', label: 'Interview rounds' },
] as const
type VacancyTab = (typeof vacancyTabs)[number]['id']

const expiredDraftMessage = 'Edit the draft and choose a future application deadline before publishing.'
const uncertainActionMessage = 'Could not confirm the change. Check the refreshed vacancy status before retrying.'

const deadlineFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Colombo', dateStyle: 'medium', timeStyle: 'short',
})
const tableDateFormat = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Colombo', dateStyle: 'medium' })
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

export default function RecruiterVacancyWorkspace(props: StaffWorkspaceProps) {
  const { accessToken } = props
  const [section, setSection] = useState<StaffSection>('dashboard')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [vacancyTab, setVacancyTab] = useState<VacancyTab>('overview')
  const [roundsSaving, setRoundsSaving] = useState(false)
  const roundsEditor = useRef<InterviewRoundsEditorHandle>(null)
  const [applicantVacancy, setApplicantVacancy] = useState('')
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
    if (pending.current || action || !canLeaveRounds()) return
    setNotice('')
    setError('')
    setSection('vacancies')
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
      setSelectedId(vacancy.id)
      reload()
    } catch {
      setError('Could not confirm the save. Reload vacancies before retrying.')
    } finally {
      pending.current = false
      setBusy(false)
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
    }
  }

  function canLeaveRounds() {
    return roundsEditor.current?.confirmLeave() ?? true
  }

  function navigate(next: StaffSection, applicantVacancyId = '') {
    if (pending.current || !canLeaveRounds()) return false
    setSection(next)
    setSelectedId(null)
    setEditor(null)
    setAction(null)
    setVacancyTab('overview')
    setApplicantVacancy(applicantVacancyId)
    setError('')
    setNotice('')
    return true
  }

  function openVacancy(vacancy: Vacancy) {
    if (!navigate('vacancies')) return
    setSelectedId(vacancy.id)
  }

  function selectVacancyTab(next: VacancyTab) {
    if (next === vacancyTab || !canLeaveRounds()) return
    setVacancyTab(next)
    setAction(null)
  }

  const original = editor?.kind === 'edit' ? editor.vacancy : null
  const vacancy = state.kind === 'ready' ? state.rows.find(row => row.id === selectedId) : undefined
  const dashboard = section === 'dashboard'
  const detailTitle = vacancyTab === 'overview' ? undefined : vacancyTabs.find(tab => tab.id === vacancyTab)?.label
  const workspaceBusy = busy || roundsSaving
  const createAction = <button type="button" className="staff-button staff-button--primary"
    disabled={state.kind !== 'ready'} onClick={() => start({ kind: 'new' })}>Create vacancy</button>

  return (
    <StaffPortalLayout {...props} sections={sections} section={section} navigate={navigate} busy={workspaceBusy}
      onLogout={() => { if (canLeaveRounds()) props.onLogout() }}>
      {section === 'applicants' ? (
        <RecruiterApplicants accessToken={accessToken} initialVacancyId={applicantVacancy} />
      ) : (
        <>
          {editor ? (
            <>
              <StaffBack onClick={() => { setEditor(null); setError('') }} disabled={busy}>Back to vacancies</StaffBack>
              <StaffHeading title={original ? 'Edit vacancy' : 'Create vacancy'}
                description="Save vacancy details and a future application deadline." />
              <div className="staff-split staff-panel">
                <form key={original?.id ?? 'new'} className="staff-form staff-split__main" noValidate onSubmit={save}>
                  <h2>Job details</h2>
                  <label>Job title<input name="title" required defaultValue={original?.title} disabled={busy} /></label>
                  <label>Job description<textarea name="description" required rows={4}
                    defaultValue={original?.description} disabled={busy} /></label>
                  <label>Application deadline (Sri Lanka time)
                    <input type="datetime-local" name="deadline" step={60} required
                      defaultValue={original ? localDeadline(original.closes_at) : ''} disabled={busy} />
                  </label>
                  {error && <p role="alert" className="staff-feedback staff-feedback--error">{error}</p>}
                  <div className="staff-form-actions">
                    <button type="button" className="staff-button" disabled={busy} onClick={() => {
                      setEditor(null)
                      setError('')
                      reload()
                    }}>Cancel</button>
                    <button type="submit" className="staff-button staff-button--primary" disabled={busy}>
                      {busy ? 'Saving…' : original ? 'Save draft changes' : 'Save draft'}
                    </button>
                  </div>
                </form>
                <aside className="staff-split__side">
                  <h2>Publishing checklist</h2>
                  <dl className="staff-facts">
                    <div><dt>Job details</dt><dd>Required to publish</dd></div>
                    <div><dt>Deadline</dt><dd>Sri Lanka time</dd></div>
                  </dl>
                  <p>Drafts are not visible in candidate openings.</p>
                </aside>
              </div>
            </>
          ) : (
            <>
              {selectedId && <StaffBack onClick={() => navigate('vacancies')} disabled={workspaceBusy}>Back to vacancies</StaffBack>}
              <StaffHeading title={detailTitle && vacancy ? detailTitle
                : vacancy?.title ?? (dashboard ? 'Recruiter / HR Dashboard' : 'Vacancies')}
                description={detailTitle && vacancy ? vacancy.title : selectedId ? undefined
                  : dashboard ? 'Manage your assigned vacancies and review applications.'
                    : 'Create, publish and manage your assigned vacancies.'}
                action={detailTitle ? undefined : vacancy && vacancy.status !== 'draft'
                  ? <button className="staff-button staff-button--primary" type="button" disabled={busy}
                    onClick={() => navigate('applicants', vacancy.id)}>View applicants</button> : !selectedId ? createAction : undefined}
              />
              {notice && <p className="staff-feedback" role="status">{notice}</p>}
              {error && <p className="staff-feedback staff-feedback--error" role="alert">{error}</p>}
              {state.kind === 'loading' && <p className="staff-panel staff-state" role="status">Loading vacancies…</p>}
              {state.kind === 'error' && <div className="staff-panel staff-state">
                <p role="alert">{state.message}</p>
                <button type="button" className="staff-button" onClick={reload}>Try again</button>
              </div>}
              {state.kind === 'ready' && selectedId && !vacancy && (
                <p className="staff-panel staff-state" role="status">This vacancy is no longer assigned to your account.</p>
              )}
              {vacancy && (
                <>
                  <nav className="staff-tabs" aria-label="Vacancy detail">
                    {vacancyTabs.map(({ id, label }) => (
                      <button key={id} type="button" aria-current={vacancyTab === id ? 'page' : undefined}
                        disabled={workspaceBusy} onClick={() => selectVacancyTab(id)}>{label}</button>
                    ))}
                    {vacancy.status !== 'draft' && <button type="button" disabled={workspaceBusy}
                      onClick={() => navigate('applicants', vacancy.id)}>Applicants</button>}
                  </nav>
                  <div className="staff-split staff-panel">
                    <div className={'staff-split__main' + (vacancyTab === 'overview' ? '' : ' staff-workflow')}>
                      {vacancyTab === 'rounds' && (
                        <VacancyInterviewRounds key={vacancy.id} vacancyId={vacancy.id} accessToken={accessToken}
                          onSavingChange={setRoundsSaving} ref={roundsEditor} />
                      )}
                      {vacancyTab === 'criteria' && (
                        <VacancyCriteriaDraft key={vacancy.id} vacancyId={vacancy.id} accessToken={accessToken} />
                      )}
                      {vacancyTab === 'overview' && (
                        <>
                          <h2>Job description</h2>
                          <p className="staff-job-description">{vacancy.description}</p>
                          <div className="staff-divider">
                            <h3>Screening criteria</h3>
                            <button type="button" className="staff-button" disabled={busy}
                              onClick={() => selectVacancyTab('criteria')}>View criteria</button>
                          </div>
                        </>
                      )}
                    </div>
                    <aside className="staff-split__side">
                      <h2>Vacancy details</h2>
                      <dl className="staff-facts">
                        <div><dt>Status</dt><dd><StaffBadge value={vacancy.status} /></dd></div>
                        <div><dt>Deadline</dt><dd><time dateTime={vacancy.closes_at}>
                          {deadlineFormat.format(new Date(vacancy.closes_at))}
                        </time></dd></div>
                      </dl>
                      {vacancyTab === 'criteria' && <div className="staff-divider">
                        <h3>Source job description</h3>
                        <p className="staff-job-description">{vacancy.description}</p>
                      </div>}
                      {vacancyTab === 'overview' && (
                        <>
                          {vacancy.status !== 'closed' && state.kind === 'ready' && Date.parse(vacancy.closes_at) <= state.loadedAt && (
                            <p>Deadline passed. Applications are unavailable.</p>
                          )}
                          <div className="staff-inline-actions">
                            {vacancy.status === 'draft' && <>
                              <button type="button" className="staff-button" disabled={busy || Boolean(action)}
                                onClick={() => start({ kind: 'edit', vacancy })}>Edit draft</button>
                              <button type="button" className="staff-button staff-button--primary" disabled={busy || Boolean(action)}
                                onClick={() => chooseAction('publish', vacancy)}>Publish vacancy</button>
                            </>}
                            {vacancy.status === 'published' && <button type="button" className="staff-button" disabled={busy || Boolean(action)}
                              onClick={() => chooseAction('close', vacancy)}>Close vacancy</button>}
                          </div>
                          {action?.vacancy.id === vacancy.id && (
                            <div className="staff-divider staff-state" role="group"
                              aria-label={action.kind === 'publish' ? 'Confirm publication' : 'Confirm closure'}>
                              <p>{action.kind === 'publish'
                                ? 'Publish this vacancy? Candidates can apply while it is open and before the deadline.'
                                : 'Close this vacancy? New applications will stop. Existing applications are retained.'}</p>
                              <div className="staff-inline-actions">
                                <button type="button" className="staff-button" disabled={busy} onClick={() => setAction(null)}>Cancel</button>
                                <button type="button" className="staff-button staff-button--primary"
                                  disabled={busy} onClick={() => void confirmAction()}>
                                  {busy ? 'Saving…' : action.kind === 'publish' ? 'Confirm publish' : 'Confirm close'}
                                </button>
                              </div>
                            </div>
                          )}
                        </>
                      )}
                    </aside>
                  </div>
                </>
              )}
              {state.kind === 'ready' && !selectedId && (
                <section className="staff-panel staff-list">
                  <header className="staff-panel-heading">
                    <h2>Assigned vacancies</h2>
                    {dashboard ? <button type="button" className="staff-link"
                      onClick={() => navigate('vacancies')}>All vacancies</button>
                      : <button type="button" className="staff-link" onClick={() => { setNotice(''); reload() }}>Refresh vacancies</button>}
                  </header>
                  {state.rows.length === 0 ? <p role="status">No vacancies assigned yet.</p> : (
                    <StaffTable label="Assigned vacancies" compact>
                      <thead><tr><th scope="col">Vacancy</th><th scope="col">Status</th><th scope="col">Closing date</th><th scope="col">Action</th></tr></thead>
                      <tbody>
                        {(dashboard ? state.rows.slice(0, 3) : state.rows).map(row => (
                          <tr key={row.id}>
                            <th scope="row">{row.title}</th>
                            <td><StaffBadge value={row.status} /></td>
                            <td><time dateTime={row.closes_at}>{tableDateFormat.format(new Date(row.closes_at))}</time></td>
                            <td><button type="button" className="staff-link" onClick={() => {
                              openVacancy(row)
                              if (row.status === 'draft') start({ kind: 'edit', vacancy: row })
                            }}>
                              {row.status === 'draft' ? 'Edit draft' : dashboard ? 'View vacancy' : 'View'}
                              <span className="sr-only">: {row.title}</span>
                            </button>{row.status === 'draft' && (
                              <button type="button" className="staff-link staff-adjacent-link" onClick={() => openVacancy(row)}>
                                View<span className="sr-only">: {row.title}</span>
                              </button>
                            )}</td>
                          </tr>
                        ))}
                      </tbody>
                    </StaffTable>
                  )}
                </section>
              )}
            </>
          )}
        </>
      )}
    </StaffPortalLayout>
  )
}
