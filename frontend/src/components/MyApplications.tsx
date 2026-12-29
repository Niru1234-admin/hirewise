import { useEffect, useRef } from 'react'
import { CandidateBackLink, CandidateDate, CandidatePageError, CandidatePageHeading } from './CandidatePageParts'
import { CandidatePortalIcon } from './CandidatePortalLayout'
import { CandidateStatusBadge } from './CandidateStatusBadge'
import { applicationPath, candidatePages } from './candidateRoutes'
import { useCandidateResource } from './useCandidateResource'
import { CandidateInterviews, type Interview } from './InterviewDetails'
import InterviewAiConsent from './InterviewAiConsent'
import WithdrawApplicationAction from './WithdrawApplicationAction'

type ApplicationSummary = {
  application_id: string
  vacancy_title: string
  submitted_at?: string | null
  status?: string | null
}

const labels = new Map([
  ['submitted', 'Submitted'],
  ['screening', 'Screening'],
  ['shortlisted', 'Shortlisted'],
  ['rejected', 'Not selected'],
  ['withdrawn', 'Withdrawn'],
])

function StatusBadge({ status }: { status?: string | null }) {
  return <CandidateStatusBadge status={status ?? undefined}>
    {labels.get(status ?? '') ?? 'Status unavailable'}
  </CandidateStatusBadge>
}

function ViewApplication({ application }: { application: ApplicationSummary }) {
  return <a className="candidate-page__text-link" href={applicationPath(application.application_id)}
    aria-label={'View application: ' + application.vacancy_title}>
    View application <CandidatePortalIcon name="right" />
  </a>
}

function ApplicationProgress({ application, accessToken, retry, onWithdrawn }: {
  application: ApplicationSummary
  accessToken: string
  retry: () => void
  onWithdrawn: () => void
}) {
  const invitations = useCandidateResource<Interview[]>(
    '/api/me/applications/' + encodeURIComponent(application.application_id) + '/interviews', accessToken,
  )
  const hasInvitation = invitations.state.kind === 'ready'
    && invitations.state.data.some(interview => interview.status === 'invited')
  const pendingWithdrawals = useRef(new Set<string>())
  const outcome = useRef<HTMLParagraphElement>(null)
  const status = application.status
  const withdrawn = status === 'withdrawn'
  const wasWithdrawn = useRef(withdrawn)

  useEffect(() => {
    if (withdrawn && !wasWithdrawn.current) outcome.current?.focus()
    wasWithdrawn.current = withdrawn
  }, [withdrawn])

  return (
    <div className="candidate-page">
      <CandidateBackLink href={candidatePages.applications}>My Applications</CandidateBackLink>
      <CandidatePageHeading title={application.vacancy_title}>
        <p>Surge Global{application.submitted_at && <> · Applied <CandidateDate value={application.submitted_at} /></>}</p>
      </CandidatePageHeading>
      <div className="candidate-page__columns candidate-page__progress">
        <section className="candidate-page__panel candidate-page__stack candidate-page__history">
          <div className="candidate-page__section-heading"><h2>Application history</h2><StatusBadge status={status} /></div>
          <ol className="candidate-page__timeline">
            <li>
              <strong>Application submitted</strong>
              <CandidateDate value={application.submitted_at} />
              <p>Your application and CV were received.</p>
            </li>
          </ol>
        </section>
        <div className="candidate-page__stack">
          <CandidateInterviews resource={invitations} />
          <InterviewAiConsent key={application.application_id} applicationId={application.application_id} token={accessToken} />
          <section className="candidate-page__panel candidate-page__stack candidate-page__side candidate-page__next">
            <div className="candidate-page__next-intro">
              <h2>Next step</h2>
              {withdrawn
                ? <>
                  <p ref={outcome} tabIndex={-1} role="status">
                    Your application has been withdrawn. No further action is required. You can explore other open roles.
                  </p>
                  <a className="candidate-page__button" href={candidatePages.jobs}>Browse jobs</a>
                </>
                : status === 'rejected'
                  ? <p>This application is no longer being considered.</p>
                  : hasInvitation ? <p>Review the arrangements in your interview invitation.</p>
                  : status && labels.has(status) ? <>
                    <strong>Await the next update</strong>
                    <p>No action is needed right now.</p>
                  </> : <p>Next-step information is unavailable.</p>}
            </div>
            <WithdrawApplicationAction applicationId={application.application_id} vacancyTitle={application.vacancy_title}
              status={status} accessToken={accessToken} pendingWithdrawals={pendingWithdrawals}
              onWithdrawn={() => {
                onWithdrawn()
                invitations.retry()
              }} onReload={retry} />
          </section>
          <section className="candidate-page__panel candidate-page__stack candidate-page__side candidate-page__submitted-cv">
            <h2>Submitted CV</h2>
            <div className="candidate-page__icon-text"><CandidatePortalIcon name="file" />
              <div><strong>CV received</strong><p>PDF submitted with this application.</p></div>
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}

export default function MyApplications({ accessToken }: { accessToken: string }) {
  const { state, retry, update } = useCandidateResource<ApplicationSummary[]>('/api/me/applications', accessToken)
  const selected = new URLSearchParams(window.location.search).get('application')

  if (state.kind === 'loading') return <p role="status">Loading applications…</p>
  if (state.kind === 'error') return <CandidatePageError retry={retry}>
    {state.status === 401 ? 'Your session has expired. Please sign in again.' : 'Couldn’t load your applications.'}
  </CandidatePageError>

  if (selected) {
    const application = state.data.find(row => row.application_id === selected)
    return application ? <ApplicationProgress application={application} accessToken={accessToken} retry={retry}
      onWithdrawn={() => update(rows => rows.map(row => row.application_id === selected ? { ...row, status: 'withdrawn' } : row))} />
      : <div className="candidate-page">
        <CandidateBackLink href={candidatePages.applications}>My Applications</CandidateBackLink>
        <CandidatePageError>This application is unavailable.</CandidatePageError>
      </div>
  }

  return (
    <div className="candidate-page">
      <CandidatePageHeading title="My Applications" />
      <p className="candidate-page__count">{state.data.length} {state.data.length === 1 ? 'application' : 'applications'} total</p>
      {state.data.length === 0 ? (
        <section className="candidate-page__panel candidate-page__empty">
          <h2>No applications yet</h2>
          <p>When you apply for a role, you can track its progress here.</p>
          <a className="candidate-page__button candidate-page__button--primary" href={candidatePages.jobs}>Browse jobs</a>
        </section>
      ) : <>
        <div className="candidate-page__application-table">
          <table aria-label="My Applications">
            <thead><tr><th scope="col">Role</th><th scope="col">Applied on</th>
              <th scope="col">Status</th><th scope="col">Action</th></tr></thead>
            <tbody>{state.data.map(application => <tr key={application.application_id}>
              <th scope="row">{application.vacancy_title}</th>
              <td>{application.submitted_at ? <CandidateDate value={application.submitted_at} /> : 'Unavailable'}</td>
              <td><StatusBadge status={application.status} /></td>
              <td><ViewApplication application={application} /></td>
            </tr>)}</tbody>
          </table>
        </div>
        <ul className="candidate-page__application-cards" aria-label="My Applications" role="list">
          {state.data.map(application => <li key={application.application_id}>
            <div>
              <h2>{application.vacancy_title}</h2>
              {application.submitted_at && <p>Applied <CandidateDate value={application.submitted_at} /></p>}
            </div>
            <div className="candidate-page__application-actions">
              <StatusBadge status={application.status} />
              <ViewApplication application={application} />
            </div>
          </li>)}
        </ul>
      </>}
    </div>
  )
}
