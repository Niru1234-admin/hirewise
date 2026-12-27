import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode, RefObject } from 'react'
import ApplicantFiltersForm from './ApplicantFiltersForm'
import ApplicantMatchScore, { type ApplicantMatchFields } from './ApplicantMatchScore'
import RecruiterInterviews from './RecruiterInterviews'
import SubmittedCv from './SubmittedCv'
import CvProfile from './CvProfile'
import ManualScreening from './ManualScreening'
import { StaffBack, StaffBadge, StaffHeading, StaffTable } from './StaffPortalLayout'

type Vacancy = { id: string; title: string }

type Applicant = {
  application_id: string
  candidate_name: string
  submitted_at: string
  status: string
}

type ListedApplicant = Applicant & { cv_needs_review: boolean } & Partial<ApplicantMatchFields>

type ApplicantDetail = Applicant & {
  vacancy_id: string
  vacancy_title: string
  ai_consent: 'accepted' | 'declined' | null
}

type NextStage = 'screening' | 'shortlisted' | 'rejected'

const rejectableStatuses = new Set(['submitted', 'screening', 'shortlisted'])

const stageActions: Partial<Record<string, { status: NextStage; label: string }>> = {
  submitted: { status: 'screening', label: 'Start screening' },
  screening: { status: 'shortlisted', label: 'Shortlist applicant' },
}

type LoadState<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; data: T }
  | { kind: 'error'; message: string }

const vacanciesPath = '/api/staff/recruiter/vacancies'
const requestErrors: Partial<Record<number, string>> = {
  401: 'Your session expired. Please sign in again.',
  403: 'This account does not have recruiter access.',
  404: 'The requested vacancy or application is unavailable.',
}
const submissionDate = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'Asia/Colombo',
})

function useRecruiterData<T>(path: string, accessToken: string, fallbackPath?: string) {
  const [state, setState] = useState<LoadState<T>>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function load() {
      try {
        const options: RequestInit = {
          headers: { Authorization: `Bearer ${accessToken}` },
          cache: 'no-store',
          signal: controller.signal,
        }
        let response = await fetch(path, options)
        if (fallbackPath && [404, 500, 502, 503, 504].includes(response.status) && !controller.signal.aborted) {
          response = await fetch(fallbackPath, options)
        }
        if (controller.signal.aborted) return

        if (!response.ok) {
          setState({
            kind: 'error',
            message: requestErrors[response.status] ?? 'Could not load recruiter data.',
          })
          return
        }

        const data: T = await response.json()
        if (!controller.signal.aborted) setState({ kind: 'ready', data })
      } catch {
        if (!controller.signal.aborted) {
          setState({ kind: 'error', message: 'Could not load recruiter data.' })
        }
      }
    }

    void load()
    return () => controller.abort()
  }, [path, accessToken, attempt, fallbackPath])

  const retry = useCallback(() => {
    setState({ kind: 'loading' })
    setAttempt(value => value + 1)
  }, [])

  return { state, retry, setState }
}

function LoadError({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div className="space-y-2">
      <p role="alert">{message}</p>
      <button type="button" className="staff-button" onClick={retry}>Try again</button>
    </div>
  )
}

function ApplicantStageDetail({
  vacancyId,
  applicationId,
  accessToken,
  onBack,
  onStageSaved,
  initialPanel,
}: {
  vacancyId: string
  applicationId: string
  accessToken: string
  onBack: () => void
  onStageSaved: (status: NextStage) => void
  initialPanel: 'cv' | 'stage'
}) {
  const path = `${vacanciesPath}/${encodeURIComponent(vacancyId)}/applicants/${encodeURIComponent(applicationId)}`
  const { state, retry, setState } = useRecruiterData<ApplicantDetail>(path, accessToken)
  const heading = useRef<HTMLDivElement>(null)
  const confirmation = useRef<HTMLDialogElement>(null)
  const [panel, setPanel] = useState<'cv' | 'stage' | 'interviews'>(initialPanel)
  const pendingSave = useRef<AbortController | null>(null)
  const [reason, setReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [notice, setNotice] = useState('')

  const nextAction = state.kind === 'ready' ? stageActions[state.data.status] : undefined
  const canReject = state.kind === 'ready' && rejectableStatuses.has(state.data.status)
  const withdrawn = state.kind === 'ready' && state.data.status === 'withdrawn'
  const reviewingCv = !withdrawn && panel === 'cv'

  useEffect(() => {
    heading.current?.focus()
    return () => pendingSave.current?.abort()
  }, [])

  function submitStage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (nextAction) void saveStage(nextAction.status)
  }

  async function saveStage(targetStatus: NextStage) {
    const trimmedReason = reason.trim()

    if (state.kind !== 'ready' || !trimmedReason || pendingSave.current) {
      return
    }

    const controller = new AbortController()
    pendingSave.current = controller
    setSaving(true)
    setSaveError('')
    setNotice('')

    try {
      const response = await fetch(`${path}/stage`, {
        method: 'PATCH',
        headers: {
          Authorization: `Bearer ${accessToken}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          expected_status: state.data.status,
          status: targetStatus,
          reason: trimmedReason,
        }),
        signal: controller.signal,
      })

      if (controller.signal.aborted) return

      if (response.status === 409) {
        setSaveError('The stage changed while you were viewing this application. The latest stage has been requested.')
        retry()
        return
      }

      if (!response.ok) {
        setSaveError(requestErrors[response.status] ?? 'Could not save the stage. Please try again.')
        return
      }

      const result: { status: NextStage } = await response.json()
      if (controller.signal.aborted) return

      setState({ kind: 'ready', data: { ...state.data, status: result.status } })
      onStageSaved(result.status)
      setReason('')
      setNotice(
        result.status === 'rejected' ? 'Rejection recorded.' : 'Application stage updated.',
      )
    } catch {
      if (!controller.signal.aborted) {
        setSaveError('Could not confirm the save. Reopen the application to check its current stage.')
      }
    } finally {
      pendingSave.current = null
      if (!controller.signal.aborted) setSaving(false)
    }
  }

  return (
    <div className="staff-applicant-detail" ref={heading} tabIndex={-1}>
      <StaffBack onClick={onBack} disabled={saving}>Back to applicants</StaffBack>
      {state.kind === 'loading' && <p className="staff-panel staff-state" role="status">Loading application details…</p>}
      {state.kind === 'error' && <LoadError message={state.message} retry={retry} />}
      {state.kind === 'ready' && (
        <>
          <StaffHeading title={state.data.candidate_name}
            description={`${state.data.vacancy_title} · Application submitted ${submissionDate.format(new Date(state.data.submitted_at))}`} />
          <nav className="staff-tabs" aria-label="Application detail">
            {!withdrawn && <button type="button" aria-current={panel === 'cv' ? 'page' : undefined} disabled={saving}
              onClick={() => setPanel('cv')}>CV review</button>}
            <button type="button" aria-current={panel === 'stage' || (withdrawn && panel === 'cv') ? 'page' : undefined}
              disabled={saving} onClick={() => setPanel('stage')}>Application progress</button>
            <button type="button" aria-current={panel === 'interviews' ? 'page' : undefined} disabled={saving}
              onClick={() => setPanel('interviews')}>Interviews</button>
          </nav>
          {saveError && <p className="staff-feedback staff-feedback--error" role="alert">{saveError}</p>}
          {notice && <p className="staff-feedback" role="status">{notice}</p>}
          {panel === 'interviews' ? <RecruiterInterviews path={path + '/interviews'} accessToken={accessToken} />
            : <div className="staff-split staff-panel">
            <div className="staff-split__main staff-workflow">
              {reviewingCv ? (
                state.data.ai_consent === 'accepted'
                  ? <CvProfile path={path + '/cv-profile'} accessToken={accessToken} />
                  : <ManualScreening path={path + '/manual-screening'} accessToken={accessToken}
                      declined={state.data.ai_consent === 'declined'} stage={state.data.status} />
              ) : (
                <>
                  <h2>Application progress</h2>
                  <dl className="staff-facts">
                    <div><dt>Submitted</dt><dd><time dateTime={state.data.submitted_at}>
                      {submissionDate.format(new Date(state.data.submitted_at))}
                    </time></dd></div>
                    <div><dt>Current stage</dt><dd><StaffBadge value={state.data.status} /></dd></div>
                  </dl>
                  {state.data.status === 'withdrawn' && <p>The candidate withdrew this application. Its stage cannot be changed.</p>}
                  {(nextAction || canReject) && (
                    <form onSubmit={submitStage} className="staff-form staff-divider">
                      <h3>Review and next step</h3>
                      <label>Decision reason
                        <textarea value={reason} onChange={event => setReason(event.target.value)}
                          maxLength={500} rows={3} required disabled={saving} />
                      </label>
                      <div className="staff-inline-actions">
                        {canReject && <button type="button" className="staff-button"
                          onClick={() => confirmation.current?.showModal()}
                          disabled={saving || !reason.trim()}>Reject application</button>}
                        {nextAction && <button type="submit" className="staff-button staff-button--primary"
                          disabled={saving || !reason.trim()}>{nextAction.label}</button>}
                      </div>
                      {saving && <p role="status">Saving stage change…</p>}
                    </form>
                  )}
                  <dialog ref={confirmation} className="staff-dialog" aria-labelledby="staff-reject-title">
                    <h2 id="staff-reject-title">Record rejection?</h2>
                    <p>This decision will change the application stage to rejected.</p>
                    <div className="staff-form-actions">
                      <button type="button" className="staff-button" onClick={() => confirmation.current?.close()}>Cancel</button>
                      <button type="button" className="staff-button staff-button--primary" onClick={() => {
                        confirmation.current?.close()
                        void saveStage('rejected')
                      }}>Record rejection</button>
                    </div>
                  </dialog>
                </>
              )}
            </div>
            <aside className="staff-split__side staff-workflow">
              {reviewingCv ? <>
                <h2>Submitted CV</h2>
                <SubmittedCv path={`${path}/cv`} accessToken={accessToken} />
                <div className="staff-divider">
                  <h3>Review details</h3>
                  <dl className="staff-facts">
                    <div><dt>Current stage</dt><dd><StaffBadge value={state.data.status} /></dd></div>
                  </dl>
                  <button type="button" className="staff-button staff-button--primary" onClick={() => setPanel('stage')}>
                    Review stage
                  </button>
                </div>
              </> : <>
                <h2>Application summary</h2>
                <dl className="staff-facts">
                  <div><dt>Vacancy</dt><dd>{state.data.vacancy_title}</dd></div>
                  <div><dt>Current stage</dt><dd><StaffBadge value={state.data.status} /></dd></div>
                </dl>
                {withdrawn ? <SubmittedCv path={`${path}/cv`} accessToken={accessToken} />
                  : <button type="button" className="staff-button" onClick={() => setPanel('cv')}>Review CV evidence</button>}
              </>}
            </aside>
          </div>}
        </>
      )}
    </div>
  )
}

type ApplicantListProps = {
  vacancyId: string
  accessToken: string
  vacancyControl: ReactNode
}

type ApplicantListResultsProps = ApplicantListProps & {
  rankByMatch: boolean
  filterQuery: string
  sortControl: RefObject<HTMLSelectElement | null>
  selectedApplicationId: string | null
  selectApplication: (applicant: ListedApplicant | null) => void
  initialPanel: 'cv' | 'stage'
  manualReviewOnly: boolean
}

function ApplicantList({ vacancyControl, ...props }: ApplicantListProps) {
  const [rankByMatch, setRankByMatch] = useState(false)
  const [selected, selectApplication] = useState<ListedApplicant | null>(null)
  const [manualReviewOnly, setManualReviewOnly] = useState(false)
  const [appliedFilters, setAppliedFilters] = useState({ query: '', revision: 0 })
  const sortControl = useRef<HTMLSelectElement>(null)

  return (
    <>
      <div hidden={selected !== null}>
        <StaffHeading title="Applicants" description="Review CVs and screening evidence. Decisions remain with the hiring team." />
        <ApplicantFiltersForm
          vacancyControl={vacancyControl}
          sortControl={<label>Sort by
            <select ref={sortControl} value={rankByMatch ? 'match' : 'recent'}
              onChange={event => setRankByMatch(event.target.value === 'match')}>
              <option value="recent">Newest first</option>
              <option value="match">CV skill evidence coverage</option>
            </select>
          </label>}
          reviewControl={<label className="staff-check">
            <input type="checkbox" checked={manualReviewOnly} onChange={event => setManualReviewOnly(event.target.checked)} />
            Manual review only
          </label>}
          onApply={query => setAppliedFilters(current => ({ query, revision: current.revision + 1 }))}
          onClear={() => {
            setAppliedFilters(current => ({ ...current, query: '' }))
            setManualReviewOnly(false)
          }}
        />
      </div>
      <ApplicantListResults
        key={`${props.vacancyId}:${rankByMatch ? 'match' : 'recent'}:${appliedFilters.revision}:${appliedFilters.query}`}
        {...props}
        vacancyControl={vacancyControl}
        rankByMatch={rankByMatch}
        filterQuery={appliedFilters.query}
        sortControl={sortControl}
        selectedApplicationId={selected?.application_id ?? null}
        selectApplication={selectApplication}
        initialPanel={selected && ['withdrawn', 'shortlisted', 'rejected'].includes(selected.status) ? 'stage' : 'cv'}
        manualReviewOnly={manualReviewOnly}
      />
    </>
  )
}

function ApplicantListResults({
  vacancyId,
  accessToken,
  rankByMatch,
  filterQuery,
  sortControl,
  selectedApplicationId,
  selectApplication,
  initialPanel,
  manualReviewOnly,
}: ApplicantListResultsProps) {
  const path = `${vacanciesPath}/${encodeURIComponent(vacancyId)}`
  const query = filterQuery ? `?${filterQuery}` : ''
  const fallback = rankByMatch ? undefined : `${path}/applicants${query}`
  const { state, retry, setState } = useRecruiterData<ListedApplicant[]>(
    `${path}/ranked-applicants${query}`, accessToken, fallback,
  )
  const returnFocusTo = useRef<string | null>(null)

  useEffect(() => {
    const target = returnFocusTo.current
    if (!target || selectedApplicationId !== null || state.kind !== 'ready') return

    const stillVisible = state.data.some(applicant => (
      applicant.application_id === target && (!manualReviewOnly || applicant.cv_needs_review)
    ))
    if (!stillVisible) {
      returnFocusTo.current = null
      sortControl.current?.focus()
    }
  }, [selectedApplicationId, state, manualReviewOnly, sortControl])

  if (selectedApplicationId) {
    return (
      <ApplicantStageDetail
        vacancyId={vacancyId}
        applicationId={selectedApplicationId}
        initialPanel={initialPanel}
        accessToken={accessToken}
        onStageSaved={status => {
          setState(current => {
            if (current.kind !== 'ready') return current

            return {
              kind: 'ready',
              data: current.data.map(applicant =>
                applicant.application_id === selectedApplicationId
                  ? { ...applicant, status }
                  : applicant,
              ),
            }
          })
        }}
        onBack={() => {
          returnFocusTo.current = selectedApplicationId
          selectApplication(null)
          retry()
        }}
      />
    )
  }

  if (state.kind === 'loading') return <p className="staff-panel staff-state" role="status">Loading applicants…</p>
  if (state.kind === 'error') return <div className="staff-panel staff-state"><LoadError message={state.message} retry={retry} /></div>

  const filteredApplicants = manualReviewOnly ? state.data.filter(applicant => applicant.cv_needs_review) : state.data
  const visibleApplicants = rankByMatch ? filteredApplicants : [...filteredApplicants].sort(
    (a, b) => Date.parse(b.submitted_at) - Date.parse(a.submitted_at)
      || a.application_id.localeCompare(b.application_id),
  )

  return (
    <section className="staff-panel staff-list" aria-label="Applicants">
      <header className="staff-panel-heading">
        <h2>Applicants · {visibleApplicants.length} of {state.data.length}</h2>
        {rankByMatch && <button type="button" className="staff-link" onClick={retry}>Refresh ranking</button>}
      </header>
      {rankByMatch && (
        <p className="text-sm">Ranks use documented skill coverage for shortlisting. Manual screening applications have no rank.</p>
      )}
      {visibleApplicants.length === 0 ? (
        <p role="status">{manualReviewOnly ? 'No matching applications need manual CV review.'
          : filterQuery ? 'No applications match these filters.' : 'No applications for this vacancy yet.'}</p>
      ) : (
        <StaffTable label="Applicants table">
          <thead><tr>
            <th scope="col">Candidate</th>
            <th scope="col">Stage</th>
            <th scope="col" aria-sort={rankByMatch ? 'descending' : undefined}>CV skill evidence coverage</th>
            <th scope="col">Review</th>
            <th scope="col">Action</th>
          </tr></thead>
          <tbody>{visibleApplicants.map(applicant => {
            const label = ['withdrawn', 'shortlisted', 'rejected'].includes(applicant.status) ? 'View application' : 'Review CV'
            return (
              <tr key={applicant.application_id}>
                <th scope="row">
                  {applicant.candidate_name}
                  <small><time dateTime={applicant.submitted_at}>Applied {submissionDate.format(new Date(applicant.submitted_at))}</time></small>
                </th>
                <td><StaffBadge value={applicant.status} /></td>
                <td>{applicant.status === 'withdrawn' ? '—' : <ApplicantMatchScore applicant={applicant} />}</td>
                <td>{applicant.cv_needs_review ? <StaffBadge value="manual review" />
                  : applicant.match_status === 'ready' ? <StaffBadge value="Evidence ready" /> : '—'}</td>
                <td><button type="button" className="staff-link"
                  ref={button => {
                    if (button && returnFocusTo.current === applicant.application_id) {
                      returnFocusTo.current = null
                      button.focus()
                    }
                  }}
                  onClick={() => selectApplication(applicant)}>
                  {label}<span className="sr-only">: {applicant.candidate_name}</span>
                </button></td>
              </tr>
            )
          })}</tbody>
        </StaffTable>
      )}
    </section>
  )
}

export default function RecruiterApplicants({ accessToken, initialVacancyId = '' }: {
  accessToken: string
  initialVacancyId?: string
}) {
  const { state, retry } = useRecruiterData<Vacancy[]>(vacanciesPath, accessToken)
  const [vacancyId, setVacancyId] = useState(initialVacancyId)
  const selectedVacancy = state.kind === 'ready'
    ? state.data.find(vacancy => vacancy.id === vacancyId) ?? state.data[0]
    : undefined

  if (state.kind === 'ready' && selectedVacancy) {
    return <ApplicantList vacancyId={selectedVacancy.id} accessToken={accessToken}
      vacancyControl={<label>Vacancy
        <select value={selectedVacancy.id} onChange={event => setVacancyId(event.target.value)}>
          {state.data.map(vacancy => <option key={vacancy.id} value={vacancy.id}>{vacancy.title}</option>)}
        </select>
      </label>}
    />
  }

  return (
    <>
      <StaffHeading title="Applicants" description="Review CVs and screening evidence. Decisions remain with the hiring team." />
      <div className="staff-panel staff-state">
        {state.kind === 'loading' && <p role="status">Loading assigned vacancies…</p>}
        {state.kind === 'error' && <LoadError message={state.message} retry={retry} />}
        {state.kind === 'ready' && <p role="status">No vacancies are assigned to your account yet.</p>}
      </div>
    </>
  )
}
