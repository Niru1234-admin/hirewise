import { useEffect, useState } from 'react'
import { ChevronRight } from '@untitledui/icons'
import { Button } from '@/components/base/buttons/button'

type Vacancy = {
  id: string
  title: string
  deadline?: string | null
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

export default function VacancyList({ accessToken }: { accessToken: string }) {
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

  if (state.status === 'loading') {
    return <p className="candidate-dashboard__state" role="status">Loading open roles…</p>
  }

  if (state.status === 'error') {
    return (
      <div className="candidate-dashboard__state">
        <p role="alert">Couldn’t load open roles.</p>
        <Button color="tertiary" className="candidate-dashboard__action" onPress={retry}>
          Try again
        </Button>
      </div>
    )
  }

  if (state.vacancies.length === 0) {
    return <p className="candidate-dashboard__state" role="status">No open roles right now.</p>
  }

  return (
    <ul className="candidate-dashboard__vacancies" aria-labelledby="candidate-view-title" role="list">
      {state.vacancies.map(vacancy => {
        const deadline = vacancy.deadline ? new Date(vacancy.deadline) : null

        return (
          <li key={vacancy.id}>
            <Button
              href={`/careers/vacancies/${encodeURIComponent(vacancy.id)}`}
              color="tertiary"
              className="candidate-dashboard__vacancy-link"
              aria-labelledby={`vacancy-title-${vacancy.id}`}
              iconTrailing={<ChevronRight aria-hidden="true" />}
            >
              <span id={`vacancy-title-${vacancy.id}`} className="candidate-dashboard__vacancy-title">
                {vacancy.title}
              </span>
              {deadline && Number.isFinite(deadline.getTime()) && (
                <span className="candidate-dashboard__meta">
                  Closes <time dateTime={vacancy.deadline ?? undefined}>{deadlineFormatter.format(deadline)}</time>
                  {' (Sri Lanka time)'}
                </span>
              )}
            </Button>
          </li>
        )
      })}
    </ul>
  )
}
