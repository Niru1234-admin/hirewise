import AiTransparencyNotice from './AiTransparencyNotice'
import ApplicationForm, { type CandidateName } from './ApplicationForm'
import { CandidateBackLink, CandidateDate, CandidatePageError, CandidatePageHeading } from './CandidatePageParts'
import { candidatePages, vacancyPath } from './candidateRoutes'
import { useCandidateResource } from './useCandidateResource'

type Vacancy = {
  id: string
  title: string
  description: string
  deadline: string
  status: 'open' | 'closed'
}

export default function VacancyDetail({ id, accessToken, candidateName }: {
  id: string
  accessToken: string
  candidateName: CandidateName
}) {
  const { state, retry } = useCandidateResource<Vacancy>('/api/vacancies/' + encodeURIComponent(id), accessToken)
  const detailsHref = vacancyPath(id)
  const applying = new URLSearchParams(window.location.search).get('apply') === '1'

  return (
    <div className="candidate-page">
      {state.kind === 'loading' && <p role="status">Loading vacancy…</p>}
      {state.kind === 'error' && <>
        <CandidateBackLink href={candidatePages.jobs}>Jobs</CandidateBackLink>
        {state.status === 404 || state.status === 422
          ? <CandidatePageError>This vacancy is no longer available.</CandidatePageError>
          : <CandidatePageError retry={retry}>{state.status === 401
            ? 'Your session has expired. Please sign in again.'
            : 'Couldn’t load this vacancy.'}</CandidatePageError>}
      </>}
      {state.kind === 'ready' && (applying && state.data.status === 'open' ? (
        <ApplicationForm key={id} vacancyId={id} vacancyTitle={state.data.title}
          accessToken={accessToken} candidateName={candidateName} onVacancyUnavailable={retry} />
      ) : (
        <>
          <CandidateBackLink href={candidatePages.jobs}>Jobs</CandidateBackLink>
          <CandidatePageHeading title={state.data.title}>
            <p>Surge Global</p>
            {state.data.deadline && <p>Listed deadline <CandidateDate value={state.data.deadline} format="deadline" /> (Sri Lanka time)</p>}
          </CandidatePageHeading>
          {state.data.status === 'open' && (
            <a className="candidate-page__button candidate-page__button--primary candidate-page__mobile-apply"
              href={detailsHref + '?apply=1'}>Apply for this job</a>
          )}
          <div className="candidate-page__columns candidate-page__columns--vacancy">
            <article className="candidate-page__panel candidate-page__stack">
              <h2>Job description</h2>
              {state.data.description ? <p className="candidate-page__description">{state.data.description}</p>
                : <p>A description is unavailable for this role.</p>}
              <AiTransparencyNotice />
            </article>
            <aside className={'candidate-page__panel candidate-page__stack candidate-page__side' +
              (state.data.status === 'open' ? ' candidate-page__apply-summary' : '')}>
              {state.data.status === 'open' ? <>
                <h2>Before you apply</h2>
                <p>You’ll need a PDF résumé.</p>
                <a className="candidate-page__button candidate-page__button--primary" href={detailsHref + '?apply=1'}>
                  Apply for this job
                </a>
              </> : <>
                <h2>Applications closed</h2>
                <p>This role is no longer accepting applications.</p>
                <a className="candidate-page__button" href={candidatePages.jobs}>Browse jobs</a>
              </>}
            </aside>
          </div>
          {state.data.status === 'open' && (
            <a className="candidate-page__button candidate-page__button--primary candidate-page__mobile-apply"
              href={detailsHref + '?apply=1'}>Apply for this job</a>
          )}
        </>
      ))}
    </div>
  )
}
