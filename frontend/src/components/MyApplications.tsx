import { useEffect, useState } from 'react'
import { Button } from '@/components/base/buttons/button'
import { CandidateStatusBadge } from './CandidateStatusBadge'

type ApplicationSummary = {
  application_id: string
  vacancy_title: string
  submitted_at?: string | null
  status?: string | null
}

type HistoryState =
  | { kind: 'loading' }
  | { kind: 'ready'; applications: ApplicationSummary[] }
  | { kind: 'error'; message: string }

const submittedDate = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium',
  timeZone: 'Asia/Colombo',
})

const applicationStatusLabels = new Map<string, string>([
  ['submitted', 'Submitted'],
  ['screening', 'Screening'],
  ['shortlisted', 'Shortlisted'],
  ['rejected', 'Rejected'],
])

export default function MyApplications({
  accessToken,
}: {
  accessToken: string
}) {
  const [state, setState] = useState<HistoryState>({ kind: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadApplications() {
      try {
        const response = await fetch('/api/me/applications', {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal: controller.signal,
        })

        if (controller.signal.aborted) return

        if (response.status === 401) {
          setState({ kind: 'error', message: 'Your session has expired. Please sign in again.' })
          return
        }

        if (!response.ok) throw new Error('Application request failed')

        const applications: ApplicationSummary[] = await response.json()

        if (!controller.signal.aborted) {
          setState({ kind: 'ready', applications })
        }
      } catch {
        if (!controller.signal.aborted) {
          setState({ kind: 'error', message: 'Couldn’t load your applications.' })
        }
      }
    }

    void loadApplications()
    return () => controller.abort()
  }, [accessToken, attempt])

  function retry() {
    setState({ kind: 'loading' })
    setAttempt(previous => previous + 1)
  }

  if (state.kind === 'loading') {
    return <p className="candidate-dashboard__state" role="status">Loading applications…</p>
  }

  if (state.kind === 'error') {
    return (
      <div className="candidate-dashboard__state">
        <p role="alert">{state.message}</p>
        <Button color="tertiary" className="candidate-dashboard__action" onPress={retry}>
          Try again
        </Button>
      </div>
    )
  }

  if (state.applications.length === 0) {
    return (
      <div className="candidate-dashboard__state">
        <p role="status">You haven’t applied for any roles yet.</p>
        <Button href="/candidate" color="tertiary" className="candidate-dashboard__action">
          Browse open roles
        </Button>
      </div>
    )
  }

  const rows = state.applications.map(application => {
    const timestamp = application.submitted_at
    const date = timestamp ? new Date(timestamp) : null

    return {
      id: application.application_id,
      title: application.vacancy_title,
      date: date && Number.isFinite(date.getTime())
        ? <time dateTime={timestamp ?? undefined}>{submittedDate.format(date)}</time>
        : null,
      status: applicationStatusLabels.get(application.status ?? '') ?? 'Status unavailable',
    }
  })
  const hasDates = rows.some(row => row.date !== null)

  return (
    <div className="candidate-dashboard__applications">
      <table className="candidate-dashboard__table" aria-labelledby="candidate-view-title">
        <thead>
          <tr>
            <th scope="col">Role</th>
            {hasDates && <th scope="col">Submitted</th>}
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(row => (
            <tr key={row.id}>
              <th scope="row">{row.title}</th>
              {hasDates && <td className="candidate-dashboard__meta">{row.date ?? '—'}</td>}
              <td><CandidateStatusBadge>{row.status}</CandidateStatusBadge></td>
            </tr>
          ))}
        </tbody>
      </table>
      <ul className="candidate-dashboard__application-list" aria-labelledby="candidate-view-title" role="list">
        {rows.map(row => (
          <li key={row.id}>
            <p className="candidate-dashboard__application-title">{row.title}</p>
            {row.date && <p className="candidate-dashboard__meta">Submitted {row.date}</p>}
            <CandidateStatusBadge>{row.status}</CandidateStatusBadge>
          </li>
        ))}
      </ul>
    </div>
  )
}
