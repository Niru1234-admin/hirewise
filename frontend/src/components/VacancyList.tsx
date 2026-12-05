import { useEffect, useState } from 'react'

type Vacancy = {
  id: string
  title: string
  description: string
  deadline: string
}

type VacancyState =
  | { status: 'loading' }
  | { status: 'ready'; vacancies: Vacancy[] }
  | { status: 'error' }

const deadlineFormatter = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'long',
  timeStyle: 'short',
  timeZone: 'Asia/Colombo',
})

export default function VacancyList({ accessToken}: { accessToken: string }) {
  const [state, setState] = useState<VacancyState>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    async function loadVacancies() {
      try {
        const response = await fetch('/api/vacancies', {
            headers: { Authorization: `Bearer ${accessToken}` },
            signal: controller.signal,
        })

        if (!response.ok) {
          throw new Error('Vacancy request failed')
        }

        const vacancies: Vacancy[] = await response.json()

        if (!controller.signal.aborted) {
          setState({ status: 'ready', vacancies })
        }
      } catch {
        if (!controller.signal.aborted) {
          setState({ status: 'error' })
        }
      }
    }

    void loadVacancies()
    return () => controller.abort()
  }, [accessToken, attempt])

  function retry() {
    setState({ status: 'loading' })
    setAttempt(previous => previous + 1)
  }

  return (
    <section id="openings" className="openings" aria-labelledby="openings-title">
      <h2 id="openings-title">Current openings</h2>

      {state.status === 'loading' && (
        <p role="status">Loading open roles…</p>
      )}

      {state.status === 'error' && (
        <div>
          <p role="alert">We couldn’t load the openings.</p>
          <button type="button" onClick={retry}>Try again</button>
        </div>
      )}

      {state.status === 'ready' && state.vacancies.length === 0 && (
        <p>No open roles at the moment.</p>
      )}

      {state.status === 'ready' && state.vacancies.map(vacancy => (
        <details className="vacancy" key={vacancy.id}>
          <summary>{vacancy.title}</summary>
          <p className="description">{vacancy.description}</p>
          <p>
            <strong>Applications close </strong>
            <time dateTime={vacancy.deadline}>
              {deadlineFormatter.format(new Date(vacancy.deadline))}
              {' (Sri Lanka time)'}
            </time>
          </p>

          <a
            className="vacancy-detail-link"
            href={`/careers/vacancies/${encodeURIComponent(vacancy.id)}`}
          >
            View details
          </a>
        </details>
      ))}
    </section>
  )
}