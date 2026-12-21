import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, RefObject } from 'react'
import { Button } from './base/buttons/button'
import ApplicantFiltersForm from './ApplicantFiltersForm'
import ApplicantMatchScore, { type ApplicantMatchFields } from './ApplicantMatchScore'
import SubmittedCv from './SubmittedCv'
import CvProfile from './CvProfile'
import VacancyCriteriaDraft from './VacancyCriteriaDraft'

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

function useRecruiterData<T>(path: string, accessToken: string) {
  const [state, setState] = useState<LoadState<T>>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function load() {
      try {
        const response = await fetch(path, {
          headers: { Authorization: `Bearer ${accessToken}` },
          cache: 'no-store',
          signal: controller.signal,
        })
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
  }, [path, accessToken, attempt])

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
      <Button className="staff-auth__primary" onPress={retry}>Try again</Button>
    </div>
  )
}

function ApplicantStageDetail({
  vacancyId,
  applicationId,
  accessToken,
  onBack,
  onStageSaved,
}: {
  vacancyId: string
  applicationId: string
  accessToken: string
  onBack: () => void
  onStageSaved: (status: NextStage) => void
}) {
  const path = `${vacanciesPath}/${encodeURIComponent(vacancyId)}/applicants/${encodeURIComponent(applicationId)}`
  const { state, retry, setState } = useRecruiterData<ApplicantDetail>(path, accessToken)
  const heading = useRef<HTMLHeadingElement>(null)
  const pendingSave = useRef<AbortController | null>(null)
  const [reason, setReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [notice, setNotice] = useState('')

  const nextAction = state.kind === 'ready' ? stageActions[state.data.status] : undefined
  const canReject = state.kind === 'ready' && rejectableStatuses.has(state.data.status)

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
    <section
      className="space-y-4 rounded-md border p-4"
      aria-labelledby="application-detail-title"
    >
      <h3
        id="application-detail-title"
        ref={heading}
        tabIndex={-1}
        className="font-semibold"
      >
        Application details
      </h3>

      <button
        type="button"
        onClick={onBack}
        className="rounded-md border bg-white px-3 py-2 text-sm font-medium text-black focus-visible:outline-2"
      >
        Back to applicants
      </button>

      {state.kind === 'loading' && <p role="status">Loading application details…</p>}
      {state.kind === 'error' && <LoadError message={state.message} retry={retry} />}

      {state.kind === 'ready' && (
        <dl className="grid gap-4 sm:grid-cols-2">
          <div>
            <dt>Current stage</dt>
            <dd className="font-semibold capitalize">
              {state.data.status.replace(/_/g, ' ')}
            </dd>
          </div>
          <div>
            <dt>Applicant</dt>
            <dd className="[overflow-wrap:anywhere]">{state.data.candidate_name}</dd>
          </div>
          <div>
            <dt>Vacancy</dt>
            <dd>{state.data.vacancy_title}</dd>
          </div>
          <div>
            <dt>Submitted (Sri Lanka time)</dt>
            <dd>
              <time dateTime={state.data.submitted_at}>
                {submissionDate.format(new Date(state.data.submitted_at))}
              </time>
            </dd>
          </div>
        </dl>
      )}
      {state.kind === 'ready' && (
        <SubmittedCv
          key={`submitted-cv-${applicationId}`}
          path={`${path}/cv`}
          accessToken={accessToken}
        />
      )}
      {state.kind === 'ready' && (
        <CvProfile
          key={applicationId}
          path={`${path}/cv-profile`}
          accessToken={accessToken}
        />
      )}

      {saveError && <p role="alert">{saveError}</p>}
      {notice && <p role="status">{notice}</p>}

      {(nextAction || canReject) && (
        <form onSubmit={submitStage} className="grid max-w-lg gap-2 border-t pt-4">
          <label htmlFor="application-stage-reason">Reason for the stage change</label>
          <textarea
            id="application-stage-reason"
            className="w-full rounded-md border p-2"
            value={reason}
            onChange={event => setReason(event.target.value)}
            maxLength={500}
            rows={3}
            required
            disabled={saving}
          />

          <div className="flex flex-wrap gap-2">
            {nextAction && (
              <button
                type="submit"
                disabled={saving || !reason.trim()}
                className="rounded-md border bg-white px-3 py-2 text-sm font-medium text-black focus-visible:outline-2 disabled:opacity-50"
              >
                {nextAction.label}
              </button>
            )}

            {canReject && (
              <button
                type="button"
                onClick={() => void saveStage('rejected')}
                disabled={saving || !reason.trim()}
                className="rounded-md border border-red-700 bg-white px-3 py-2 text-sm font-medium text-red-800 focus-visible:outline-2 disabled:opacity-50"
              >
                Reject application
              </button>
            )}
          </div>

          {saving && <p role="status">Saving stage change…</p>}
        </form>
      )}
    </section>
  )
}

type ApplicantListProps = {
  vacancyId: string
  accessToken: string
  rankingRefresh: number
}

type ApplicantListResultsProps = ApplicantListProps & {
  rankByMatch: boolean
  filterQuery: string
  sortControl: RefObject<HTMLSelectElement | null>
  selectedApplicationId: string | null
  setSelectedApplicationId: (id: string | null) => void
  manualReviewOnly: boolean
  setManualReviewOnly: (checked: boolean) => void
}

function ApplicantList({ refreshRanking, ...props }: ApplicantListProps & { refreshRanking: () => void }) {
  const [rankByMatch, setRankByMatch] = useState(false)
  const [selectedApplicationId, setSelectedApplicationId] = useState<string | null>(null)
  const [manualReviewOnly, setManualReviewOnly] = useState(false)
  const [appliedFilters, setAppliedFilters] = useState({ query: '', revision: 0 })
  const sortControl = useRef<HTMLSelectElement>(null)

  return (
    <div className="min-w-0 space-y-3">
      <div hidden={selectedApplicationId !== null}>
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex flex-wrap items-center gap-2 text-sm font-medium">
              Sort applicants
              <select
                ref={sortControl}
                className="min-w-0 rounded-md border px-2 py-2 focus-visible:outline-2"
                value={rankByMatch ? 'match' : 'recent'}
                onChange={event => setRankByMatch(event.target.value === 'match')}
              >
                <option value="recent">Newest first</option>
                <option value="match">CV skill evidence coverage</option>
              </select>
            </label>
            {rankByMatch && (
              <button
                type="button"
                className="rounded-md border px-3 py-2 text-sm focus-visible:outline-2"
                onClick={refreshRanking}
              >
                Refresh ranking
              </button>
            )}
          </div>
          {rankByMatch && (
            <p className="text-sm">
              This order reflects documented skill coverage. Recruiters assess suitability and make hiring decisions.
              Applicants without a current score remain visible.
            </p>
          )}
          <ApplicantFiltersForm
            onApply={query => setAppliedFilters(current => ({ query, revision: current.revision + 1 }))}
            onClear={() => {
              setAppliedFilters(current => ({ ...current, query: '' }))
              setManualReviewOnly(false)
            }}
          />
        </div>
      </div>
      <ApplicantListResults
        key={`${rankByMatch ? 'match' : 'recent'}:${appliedFilters.revision}:${appliedFilters.query}`}
        {...props}
        rankByMatch={rankByMatch}
        filterQuery={appliedFilters.query}
        sortControl={sortControl}
        selectedApplicationId={selectedApplicationId}
        setSelectedApplicationId={setSelectedApplicationId}
        manualReviewOnly={manualReviewOnly}
        setManualReviewOnly={setManualReviewOnly}
      />
    </div>
  )
}

function ApplicantListResults({
  vacancyId,
  accessToken,
  rankingRefresh,
  rankByMatch,
  filterQuery,
  sortControl,
  selectedApplicationId,
  setSelectedApplicationId,
  manualReviewOnly,
  setManualReviewOnly,
}: ApplicantListResultsProps) {
  const list = rankByMatch ? 'ranked-applicants' : 'applicants'
  const path = `${vacanciesPath}/${encodeURIComponent(vacancyId)}/${list}`
  const requestPath = filterQuery ? `${path}?${filterQuery}` : path
  const { state, retry, setState } = useRecruiterData<ListedApplicant[]>(requestPath, accessToken)
  const lastRankingRefresh = useRef(rankingRefresh)
  const returnFocusTo = useRef<string | null>(null)

  useEffect(() => {
    if (lastRankingRefresh.current === rankingRefresh) return
    lastRankingRefresh.current = rankingRefresh
    if (rankByMatch && selectedApplicationId === null) retry()
  }, [rankingRefresh, rankByMatch, retry, selectedApplicationId])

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
          setSelectedApplicationId(null)
          retry()
        }}
      />
    )
  }

  if (state.kind === 'loading') return <p role="status">Loading applicants…</p>
  if (state.kind === 'error') return <LoadError message={state.message} retry={retry} />
  if (state.data.length === 0) {
    return (
      <p role="status">
        {filterQuery ? 'No applications match these filters.' : 'No applications for this vacancy yet.'}
      </p>
    )
  }

  const reviewApplicants = state.data.filter(applicant => applicant.cv_needs_review)
  const visibleApplicants = manualReviewOnly ? reviewApplicants : state.data

  return (
    <div className="min-w-0 space-y-3">
      <label className="inline-flex items-center gap-2 text-sm font-medium">
        <input
          type="checkbox"
          className="h-4 w-4 focus-visible:outline-2 focus-visible:outline-offset-2"
          checked={manualReviewOnly}
          onChange={event => setManualReviewOnly(event.target.checked)}
        />
        Manual review only ({reviewApplicants.length})
      </label>

      {visibleApplicants.length === 0 ? (
        <p role="status">
          {filterQuery
            ? 'No applications requiring manual CV review match these filters.'
            : 'No applications need manual CV review for this vacancy.'}
        </p>
      ) : (
        <div
          className={rankByMatch ? 'overflow-x-auto focus-visible:outline-2' : 'overflow-x-auto'}
          role={rankByMatch ? 'region' : undefined}
          aria-label={rankByMatch ? 'Applicants table' : undefined}
          tabIndex={rankByMatch ? 0 : undefined}
        >
          <table className={rankByMatch ? 'w-full min-w-[36rem] text-left text-sm' : 'w-full text-left text-sm'}>
            <caption className="sr-only">
              {manualReviewOnly
                ? 'Applications requiring manual CV review'
                : 'Applications for the selected vacancy'}
            </caption>
            <thead className="border-b">
              <tr>
                <th scope="col" className="px-2 py-2">Applicant</th>
                <th scope="col" className="px-2 py-2">Submitted (Sri Lanka time)</th>
                <th scope="col" className="px-2 py-2">Status</th>
                {rankByMatch && (
                  <th scope="col" aria-sort="descending" className="px-2 py-2">CV skill evidence coverage</th>
                )}
              </tr>
            </thead>
            <tbody>
              {visibleApplicants.map(applicant => (
                <tr className="border-b align-top" key={applicant.application_id}>
                  <td className="px-2 py-2 [overflow-wrap:anywhere]">
                    <button
                      type="button"
                      className="cursor-pointer text-left underline underline-offset-2 focus-visible:outline-2"
                      ref={button => {
                        if (button && returnFocusTo.current === applicant.application_id) {
                          returnFocusTo.current = null
                          button.focus()
                        }
                      }}
                      onClick={() => setSelectedApplicationId(applicant.application_id)}
                    >
                      {applicant.candidate_name}
                    </button>
                    {applicant.cv_needs_review && (
                      <span className="mt-1 block text-xs font-medium text-amber-900">
                        Manual review needed
                      </span>
                    )}
                  </td>
                  <td className="px-2 py-2">
                    <time dateTime={applicant.submitted_at}>
                      {submissionDate.format(new Date(applicant.submitted_at))}
                    </time>
                  </td>
                  <td className="px-2 py-2 capitalize">
                    {applicant.status.replace(/_/g, ' ')}
                  </td>
                  {rankByMatch && (
                    <td className="px-2 py-2">
                      <ApplicantMatchScore applicant={applicant} />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

export default function RecruiterApplicants({ accessToken }: { accessToken: string }) {
  const { state, retry } = useRecruiterData<Vacancy[]>(vacanciesPath, accessToken)
  const [vacancyId, setVacancyId] = useState('')
  const [rankingRefresh, setRankingRefresh] = useState(0)
  const refreshRanking = useCallback(() => {
    setRankingRefresh(current => current + 1)
  }, [])
  const selectedVacancy = state.kind === 'ready'
    ? state.data.find(vacancy => vacancy.id === vacancyId)
    : undefined

  return (
    <section className="min-w-0 space-y-3" aria-labelledby="recruiter-applicants-title">
      <h2 id="recruiter-applicants-title">Applicants</h2>

      {state.kind === 'loading' && <p role="status">Loading assigned vacancies…</p>}
      {state.kind === 'error' && <LoadError message={state.message} retry={retry} />}
      {state.kind === 'ready' && state.data.length === 0 && (
        <p role="status">No vacancies are assigned to your account yet.</p>
      )}
      {state.kind === 'ready' && state.data.length > 0 && (
        <>
          <div className="grid max-w-sm gap-1">
            <label htmlFor="recruiter-vacancy">Vacancy</label>
            <select
              id="recruiter-vacancy"
              className="w-full rounded-md border p-2 focus-visible:outline-2"
              value={selectedVacancy?.id ?? ''}
              onChange={event => setVacancyId(event.target.value)}
            >
              <option value="">Choose a vacancy</option>
              {state.data.map(vacancy => (
                <option key={vacancy.id} value={vacancy.id}>{vacancy.title}</option>
              ))}
            </select>
          </div>

          {selectedVacancy && (
            <>
              <VacancyCriteriaDraft
                key={`criteria-${selectedVacancy.id}`}
                vacancyId={selectedVacancy.id}
                accessToken={accessToken}
                onCriteriaChanged={refreshRanking}
              />
              <ApplicantList
                key={selectedVacancy.id}
                vacancyId={selectedVacancy.id}
                accessToken={accessToken}
                rankingRefresh={rankingRefresh}
                refreshRanking={refreshRanking}
              />
            </>
          )}
        </>
      )}
    </section>
  )
}
