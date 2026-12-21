import { useState } from 'react'
import { CandidateDate, CandidatePageError, CandidatePageHeading } from './CandidatePageParts'
import { CandidatePortalIcon } from './CandidatePortalLayout'
import { vacancyPath } from './candidateRoutes'
import { useCandidateResource } from './useCandidateResource'

type Vacancy = {
  id: string
  title: string
  description: string
  deadline?: string | null
}

export default function VacancyList({ accessToken }: { accessToken: string }) {
  const { state, retry } = useCandidateResource<Vacancy[]>('/api/vacancies', accessToken)
  const [search, setSearch] = useState('')
  const query = search.trim().toLocaleLowerCase()
  const matches = state.kind === 'ready'
    ? state.data.filter(role => [role.title, role.description].some(text => text?.toLocaleLowerCase().includes(query)))
    : []

  return (
    <div className="candidate-page">
      <div className="candidate-page__list-toolbar">
        <CandidatePageHeading title="Jobs" />
        {state.kind === 'ready' && state.data.length > 0 && (
          <input className="candidate-page__field" type="search" aria-label="Search jobs"
            placeholder="Search jobs" value={search} onChange={event => setSearch(event.target.value)} />
        )}
      </div>
      {state.kind === 'loading' && <p role="status">Loading open roles…</p>}
      {state.kind === 'error' && <CandidatePageError retry={retry}>
        {state.status === 401 ? 'Your session has expired. Please sign in again.' : 'Couldn’t load open roles.'}
      </CandidatePageError>}
      {state.kind === 'ready' && (
        <>
          <p className="candidate-page__count" role="status">{matches.length} {matches.length === 1 ? 'open role' : 'open roles'}</p>
          {matches.length === 0 ? (
            <section className="candidate-page__panel candidate-page__empty">
              <h2>{query ? 'No jobs match your search' : 'No open roles right now'}</h2>
              {query && <button type="button" className="candidate-page__button" onClick={() => setSearch('')}>Clear search</button>}
            </section>
          ) : (
            <ul className="candidate-page__job-grid" aria-label="Open roles" role="list">
              {matches.map(role => (
                <li key={role.id} className="candidate-page__panel candidate-page__job">
                  <h2>{role.title}</h2>
                  <p>Surge Global</p>
                  <div className="candidate-page__job-footer">
                    {role.deadline && <span className="candidate-page__icon-text">
                      <CandidatePortalIcon name="calendar" /> <span>Closes <CandidateDate value={role.deadline} format="short" /></span>
                    </span>}
                    <a className="candidate-page__text-link" href={vacancyPath(role.id)} aria-label={'View job: ' + role.title}>
                      View job <CandidatePortalIcon name="right" />
                    </a>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  )
}
