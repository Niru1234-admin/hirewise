import { useCallback, useState } from 'react'
import { CandidatePageError } from './CandidatePageParts'
import InterviewEvaluation from './InterviewEvaluation'
import { StaffHeading } from './StaffPortalLayout'
import { useCandidateResource } from './useCandidateResource'
import './interviews.css'

export type Interview = {
  id: string
  vacancy_title: string
  round_number: number
  round_title: string
  round_kind: 'interview' | 'practical_assessment'
  starts_at: string
  ends_at: string
  meeting_url: string | null
  location: string | null
  status: 'scheduled' | 'invited' | 'cancelled'
  cancellation_reason: string | null
}

type AssignedInterview = Interview & { candidate_name: string }

const statusLabels = {
  scheduled: 'Scheduled',
  invited: 'Invited',
  cancelled: 'Cancelled',
}

const date = new Intl.DateTimeFormat(undefined, {
  year: 'numeric', month: 'short', day: 'numeric',
  hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
})

function joinLink(value: string | null) {
  if (!value) return null
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || url.username || url.password || url.port) return null
    const hosts = ['meet.google.com', 'teams.microsoft.com', 'teams.live.com']
    return hosts.includes(url.hostname) || /^(?:[a-z0-9-]+\.)?zoom\.us$/.test(url.hostname) ? url.href : null
  } catch {
    return null
  }
}

export function InterviewCard({ interview, children }: {
  interview: Interview | AssignedInterview
  children?: React.ReactNode
}) {
  const link = joinLink(interview.meeting_url)
  return <article className="interview-card">
    <header>
      <h3>Round {interview.round_number} · {interview.round_title}</h3>
      <span>{statusLabels[interview.status]}</span>
    </header>
    <dl>
      {'candidate_name' in interview && <div><dt>Candidate</dt><dd>{interview.candidate_name}</dd></div>}
      <div><dt>Vacancy</dt><dd>{interview.vacancy_title}</dd></div>
      <div><dt>Type</dt><dd>{interview.round_kind === 'practical_assessment' ? 'Practical assessment' : 'Interview'}</dd></div>
      <div><dt>Starts</dt><dd><time dateTime={interview.starts_at}>{date.format(new Date(interview.starts_at))}</time></dd></div>
      <div><dt>Ends</dt><dd><time dateTime={interview.ends_at}>{date.format(new Date(interview.ends_at))}</time></dd></div>
      {interview.status === 'cancelled'
        ? <div><dt>Cancellation reason</dt><dd>{interview.cancellation_reason}</dd></div>
        : <div><dt>Meeting</dt><dd>{link
          ? <a href={link} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">Join meeting</a>
          : interview.location ?? 'Unavailable'}</dd></div>}
    </dl>
    {children}
  </article>
}

export function CandidateInterviews({ resource }: {
  resource: ReturnType<typeof useCandidateResource<Interview[]>>
}) {
  const { state, retry } = resource
  return <section className="candidate-page__panel candidate-page__stack" aria-labelledby="candidate-interviews">
    <h2 id="candidate-interviews">Interview invitations</h2>
    {state.kind === 'loading' && <p role="status">Loading interview invitations…</p>}
    {state.kind === 'error' && <CandidatePageError retry={retry}>Couldn’t load interview invitations.</CandidatePageError>}
    {state.kind === 'ready' && (state.data.length
      ? state.data.map(interview => <InterviewCard key={interview.id} interview={interview} />)
      : <p>No interview invitations yet.</p>)}
  </section>
}

export function InterviewerSchedule({ accessToken }: { accessToken: string }) {
  const { state, retry } = useCandidateResource<AssignedInterview[]>('/api/staff/interviewer/interviews', accessToken)
  const [hidden, setHidden] = useState<string[]>([])
  const hide = useCallback((id: string) => setHidden(ids => ids.includes(id) ? ids : [...ids, id]), [])
  const interviews = state.kind === 'ready' ? state.data.filter(interview => !hidden.includes(interview.id)) : []
  return <>
    <StaffHeading title="Assigned interviews" />
    <section className="staff-panel staff-workflow" aria-label="Assigned interviews">
      {state.kind === 'loading' && <p role="status">Loading assigned interviews…</p>}
      {state.kind === 'error' && <div className="staff-workflow">
        <p role="alert">Couldn’t load assigned interviews.</p>
        <button className="staff-button" type="button" onClick={retry}>Try again</button>
      </div>}
      {state.kind === 'ready' && hidden.length > 0 && <div className="staff-workflow">
        <p role="alert">An interview is no longer available to you.</p>
        <button className="staff-button" type="button" onClick={() => { setHidden([]); retry() }}>Reload assigned interviews</button>
      </div>}
      {state.kind === 'ready' && (interviews.length
        ? interviews.map(interview => <InterviewCard key={interview.id} interview={interview}>
          <InterviewEvaluation interviewId={interview.id} token={accessToken} onAccessLost={hide} />
        </InterviewCard>)
        : <p>No interviews have been assigned to you.</p>)}
    </section>
  </>
}
