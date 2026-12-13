import { useEffect, useState } from 'react'
import { Button } from './base/buttons/button'

type Vacancy = { id: string; title: string }

type Applicant = {
  application_id: string
  candidate_name: string
  submitted_at: string
  status: string
}

type LoadState<T> =
  | { kind: 'loading' }
  | { kind: 'ready'; data: T }
  | { kind: 'error'; message: string }

const vacanciesPath = '/api/staff/recruiter/vacancies'
const requestErrors: Partial<Record<number, string>> = {
  401: 'Your session expired. Please sign in again.',
  403: 'This account does not have recruiter access.',
  404: 'This vacancy is no longer available to your account.',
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

function ApplicantList({
  vacancyId,
  accessToken,
}: { vacancyId: string; accessToken: string }) {
  const path = `${vacanciesPath}/${encodeURIComponent(vacancyId)}/applicants`
  const { state, retry } = useRecruiterData<Applicant[]>(path, accessToken)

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
                {applicant.candidate_name}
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
