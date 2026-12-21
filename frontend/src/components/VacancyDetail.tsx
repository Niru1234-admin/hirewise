import { useEffect, useState } from 'react';
import AiTransparencyNotice from './AiTransparencyNotice';
import ApplicationForm, { type CandidateName } from './ApplicationForm'

type Vacancy = {
    id: string
    title: string
    description: string
    deadline: string
    status: 'open' | 'closed'
}

type DetailState = 
    | {kind: 'loading'}
    | {kind: 'ready'; vacancy: Vacancy}
    | {kind: 'missing'}
    | {kind: 'error'}

const deadlineFormatter = new Intl.DateTimeFormat('en-GB', {
    dateStyle: 'long',
    timeStyle: 'short',
    timeZone: 'Asia/Colombo',
})

export default function VacancyDetail({
  id,
  accessToken,
  candidateName,
}: {
  id: string
  accessToken: string
  candidateName: CandidateName
}) {
    const [state, setState] = useState<DetailState>({ kind: 'loading' })
    const [attempt, setAttempt] = useState(0)

    useEffect(() => {
        const controller = new AbortController()

        async function loadVacancy(){
            try {
                const response = await fetch(
                    `/api/vacancies/${encodeURIComponent(id)}`,
                    {
                        headers: { Authorization: `Bearer ${accessToken}` },
                        signal: controller.signal,
                    },
                )
                
                if (controller.signal.aborted) return

                if (response.status === 404 || response.status === 422) {
                    setState({ kind: 'missing' })
                    return
                }

                if (!response.ok) {
                    throw new Error('Vacancy request failed')
                }

                const vacancy: Vacancy = await response.json()

                if (!controller.signal.aborted) {
                    setState({ kind: 'ready', vacancy})
                }
            }catch {
                if (!controller.signal.aborted){
                    setState({ kind: 'error' })
                }
            }
        }

        void loadVacancy()
        return () => controller.abort()
    }, [id, accessToken, attempt])

    function retry() {
        setState({ kind: 'loading' })
        setAttempt((prev) => prev + 1)
    }

    return (
        <main className="vacancy-page">
        <a className="vacancy-back" href="/candidate">
            ← Back to current openings
        </a>

        {state.kind === 'loading' && (
            <p role="status">Loading vacancy…</p>
         )}

        {state.kind === 'missing' && (
            <section>
            <h1>Vacancy not found</h1>
            <p>Check the link or browse our current openings.</p>
            </section>
        )}

        {state.kind === 'error' && (
            <section>
            <h1>Couldn’t load this vacancy</h1>
            <p role="alert">Please try again.</p>
            <button type="button" onClick={retry}>Try again</button>
        </section>
        )}

        {state.kind === 'ready' && (
            <article>
            <p>Careers at Surge Global</p>
            <h1>{state.vacancy.title}</h1>

            {state.vacancy.status === 'closed' ? (
                <p className="vacancy-closed">Applications closed</p>
            ) : (
                <p className="vacancy-open">Open for applications</p>
            )}

            <p className="description">{state.vacancy.description}</p>

            <p>
                <strong>Listed deadline </strong>
                <time dateTime={state.vacancy.deadline}>
                    {deadlineFormatter.format(new Date(state.vacancy.deadline))}
                {' (Sri Lanka time)'}
                </time>
            </p>

            {state.vacancy.status === 'closed' && (
                <p>Applications for this role have closed.</p>
            )}
            <AiTransparencyNotice />

            {state.vacancy.status === 'open' && (
                <ApplicationForm
                    key={state.vacancy.id}
                    vacancyId={state.vacancy.id}
                    vacancyTitle={state.vacancy.title}
                    accessToken={accessToken}
                    candidateName={candidateName}
                    onVacancyUnavailable={retry}
                />
            )}

            </article>
        )}
        </main>
    )
}