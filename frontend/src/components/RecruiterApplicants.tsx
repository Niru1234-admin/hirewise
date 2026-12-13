import { useEffect, useRef, useState } from 'react'
import { Button } from './base/buttons/button'

type Vacancy = { id: string; title: string }

type Applicant = {
  application_id: string
  candidate_name: string
  submitted_at: string
  status: string
}

type ApplicantDetail = Applicant & {
  vacancy_id: string
  vacancy_title: string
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

  function retry() {
    setState({ kind: 'loading' })
    setAttempt(value => value + 1)
  }

  return { state, retry }
}

function LoadError({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div className="space-y-2">
      <p role="alert">{message}</p>
      <Button onPress={retry}>Try again</Button>
    </div>
  )
}

function ApplicantStageDetail({
  vacancyId,
  applicationId,
  accessToken,
  onBack,
}: {
  vacancyId: string
  applicationId: string
  accessToken: string
  onBack: () => void
}) {
  const path = `${vacanciesPath}/${encodeURIComponent(vacancyId)}/applicants/${encodeURIComponent(applicationId)}`
  const { state, retry } = useRecruiterData<ApplicantDetail>(path, accessToken)
  const heading = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    heading.current?.focus()
  }, [])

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
    </section>
  )
}

function ApplicantList({
  vacancyId,
  accessToken,
}: { vacancyId: string; accessToken: string }) {
  const path = `${vacanciesPath}/${encodeURIComponent(vacancyId)}/applicants`
  const { state, retry } = useRecruiterData<Applicant[]>(path, accessToken)
  const [selectedApplicationId, setSelectedApplicationId] = useState<string | null>(null)
  const returnFocusTo = useRef<string | null>(null)

  if (selectedApplicationId) {
    return (
      <ApplicantStageDetail
        vacancyId={vacancyId}
        applicationId={selectedApplicationId}
        accessToken={accessToken}
        onBack={() => {
          returnFocusTo.current = selectedApplicationId
          setSelectedApplicationId(null)
        }}
      />
    )
  }

  if (state.kind === 'loading') return <p role="status">Loading applicants…</p>
  if (state.kind === 'error') return <LoadError message={state.message} retry={retry} />
  if (state.data.length === 0) {
    return <p role="status">No applications for this vacancy yet.</p>
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Applications for the selected vacancy</caption>
        <thead className="border-b">
          <tr>
            <th scope="col" className="px-2 py-2">Applicant</th>
            <th scope="col" className="px-2 py-2">Submitted (Sri Lanka time)</th>
            <th scope="col" className="px-2 py-2">Status</th>
          </tr>
        </thead>
        <tbody>
          {state.data.map(applicant => (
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
              </td>
              <td className="px-2 py-2">
                <time dateTime={applicant.submitted_at}>
                  {submissionDate.format(new Date(applicant.submitted_at))}
                </time>
              </td>
              <td className="px-2 py-2 capitalize">
                {applicant.status.replace(/_/g, ' ')}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function RecruiterApplicants({ accessToken }: { accessToken: string }) {
  const { state, retry } = useRecruiterData<Vacancy[]>(vacanciesPath, accessToken)
  const [vacancyId, setVacancyId] = useState('')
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
            <ApplicantList
              key={selectedVacancy.id}
              vacancyId={selectedVacancy.id}
              accessToken={accessToken}
            />
          )}
        </>
      )}
    </section>
  )
}
