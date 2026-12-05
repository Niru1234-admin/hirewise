import { useEffect, useState } from 'react'

type ApplicationSummary = {
  application_id: string
  vacancy_title: string
  submitted_at: string
  status: string
}

type HistoryState =
  | { kind: 'loading' }
  | { kind: 'ready'; applications: ApplicationSummary[] }
  | { kind: 'error'; message: string }

const submittedDate = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium',
  timeZone: 'Asia/Colombo',
})

function displayStatus(status: string) {
  const words = status.replace(/[_-]/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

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

        if (!response.ok) {
          throw new Error(
            response.status === 401
              ? 'Your session has expired. Please sign in again.'
              : 'We couldn’t load your applications. Please try again.',
          )
        }

        const applications: ApplicationSummary[] = await response.json()

        if (!controller.signal.aborted) {
          setState({ kind: 'ready', applications })
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setState({
            kind: 'error',
            message: error instanceof Error
              ? error.message
              : 'We couldn’t load your applications. Please try again.',
          })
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

  return (
    <section aria-labelledby="my-applications-heading">
      <h2 id="my-applications-heading">My applications</h2>

      {state.kind === 'loading' && (
        <p role="status">Loading your applications…</p>
      )}

      {state.kind === 'error' && (
        <>
          <p role="alert">{state.message}</p>
          <button type="button" onClick={retry}>Try again</button>
        </>
      )}

      {state.kind === 'ready' && state.applications.length === 0 && (
        <p>You haven’t submitted any applications yet.</p>
      )}

      {state.kind === 'ready' && state.applications.length > 0 && (
        <ul>
          {state.applications.map(application => (
            <li key={application.application_id}>
              <h3>{application.vacancy_title}</h3>
              <p>
                Submitted on{' '}
                <time dateTime={application.submitted_at}>
                  {submittedDate.format(new Date(application.submitted_at))}
                </time>
              </p>
              <p>Status: {displayStatus(application.status)}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}