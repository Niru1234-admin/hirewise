import { type FormEvent, useId, useRef, useState } from 'react'
import { InterviewCard, type Interview } from './InterviewDetails'
import BookingInterviewPreparation from './BookingInterviewPreparation'
import { RecruiterEvaluationReview } from './CompletedInterviewEvaluation'
import { useCandidateResource } from './useCandidateResource'

type RecruiterInterview = Interview & {
  interviewer_id: string
  version: number
  plan_version: number
  notification_status: 'pending' | 'sent' | 'failed' | null
  failed_notification_kinds: ('invite' | 'reschedule' | 'cancel')[]
}

type Workspace = {
  interviews: RecruiterInterview[]
  interviewers: { id: string; name: string }[]
  plan_version: number
  rounds: { round_number: number; title: string }[]
  can_schedule: boolean
}
type Action = { kind: 'schedule' } | { kind: 'invite' | 'reschedule' | 'cancel'; interview: RecruiterInterview }

const notifications = { pending: 'Queued for delivery', sent: 'Accepted by email provider', failed: 'Delivery failed' }
const noticeNames = { invite: 'invitation', reschedule: 'reschedule notice', cancel: 'cancellation notice' }
const labels = { schedule: 'Schedule interview', invite: 'Send invitation', reschedule: 'Reschedule', cancel: 'Cancel interview' }

function utcInput(value?: string) {
  return value ? new Date(value).toISOString().slice(0, 19) : ''
}

function InterviewActionForm({ workspace, action, busy, onClose, submit }: {
  workspace: Workspace
  action: Action
  busy: boolean
  onClose: () => void
  submit: (action: Action, values: FormData) => void
}) {
  const labelId = useId()
  const current = action.kind === 'schedule' ? undefined : action.interview
  const [mode, setMode] = useState(current?.location ? 'in-person' : 'online')
  const booking = action.kind === 'schedule' || action.kind === 'reschedule'
  const availableRounds = workspace.rounds.filter(round =>
    !workspace.interviews.some(interview => interview.round_number === round.round_number && interview.status !== 'cancelled'),
  )

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    submit(action, new FormData(event.currentTarget))
  }

  return <form className="staff-form staff-divider" onSubmit={handleSubmit} aria-label={labels[action.kind]}>
    <h3>{labels[action.kind]}</h3>
    {action.kind === 'schedule' && <label><span id={labelId + "-round"}>Round</span>
      <select name="round" aria-labelledby={labelId + "-round"} defaultValue="" required disabled={busy}>
        <option value="" disabled>Select a round</option>
        {availableRounds.map(round => <option key={round.round_number} value={round.round_number}>
          {round.round_number}. {round.title}
        </option>)}
      </select>
    </label>}
    {booking && <>
      <label><span id={labelId + "-interviewer"}>Interviewer</span>
        <select name="interviewer" aria-labelledby={labelId + "-interviewer"} defaultValue={workspace.interviewers.some(item => item.id === current?.interviewer_id)
          ? current?.interviewer_id : ''} required disabled={busy}>
          <option value="" disabled>Select an interviewer</option>
          {workspace.interviewers.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      <label>Start (UTC)<input name="starts" type="datetime-local" step="1" required disabled={busy}
        defaultValue={utcInput(current?.starts_at)} /></label>
      <label>End (UTC)<input name="ends" type="datetime-local" step="1" required disabled={busy}
        defaultValue={utcInput(current?.ends_at)} /></label>
      <label><span id={labelId + "-mode"}>Meeting type</span><select aria-labelledby={labelId + "-mode"} value={mode} onChange={event => setMode(event.target.value)} disabled={busy}>
        <option value="online">Online</option><option value="in-person">In person</option>
      </select></label>
      {mode === 'online' ? <label>Meeting link
        <input name="meeting" type="url" maxLength={2048} required disabled={busy} defaultValue={current?.meeting_url ?? ''}
          aria-describedby="interview-link-help" />
        <span id="interview-link-help">Use an HTTPS join link from Google Meet, Zoom, or Microsoft Teams.</span>
      </label> : <label>Location <input name="location" maxLength={400} required disabled={busy}
        defaultValue={current?.location ?? ''} /></label>}
    </>}
    {action.kind === 'invite' && <p>The candidate will see the invitation in HireWise. An email will be queued.</p>}
    {action.kind === 'cancel' && <label>Cancellation reason
      <input name="reason" maxLength={500} required disabled={busy} />
    </label>}
    <div className="staff-inline-actions">
      <button className="staff-button" type="button" disabled={busy} onClick={onClose}>Close form</button>
      <button className="staff-button staff-button--primary" type="submit" disabled={busy}>
        {busy ? 'Saving…' : action.kind === 'cancel' ? 'Confirm cancellation' : labels[action.kind]}
      </button>
    </div>
  </form>
}

export default function RecruiterInterviews({ path, accessToken }: { path: string; accessToken: string }) {
  const { state, retry, update } = useCandidateResource<Workspace>(path, accessToken)
  const [action, setAction] = useState<Action | null>(null)
  const [busy, setBusy] = useState(false)
  const [clock] = useState(Date.now)
  const [message, setMessage] = useState<{ error: boolean; text: string } | null>(null)
  const submitting = useRef(false)

  async function submit(request: Action, values: FormData) {
    if (state.kind !== 'ready' || submitting.current) return
    submitting.current = true
    setBusy(true)
    setMessage(null)
    try {
      const payload: Record<string, unknown> = request.kind === 'schedule'
        ? { plan_version: state.data.plan_version, round_number: Number(values.get('round')) }
        : { expected_version: request.interview.version }
      if (request.kind === 'schedule' || request.kind === 'reschedule') {
        Object.assign(payload, {
          interviewer_id: values.get('interviewer'),
          starts_at: new Date(String(values.get('starts')) + 'Z').toISOString(),
          ends_at: new Date(String(values.get('ends')) + 'Z').toISOString(),
          meeting_url: values.get('meeting'),
          location: values.get('location'),
        })
      }
      if (request.kind === 'cancel') payload.reason = values.get('reason')
      const url = request.kind === 'schedule' ? path : `${path}/${request.interview.id}/${request.kind}`
      const response = await fetch(url, {
        method: 'POST', cache: 'no-store',
        headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      if (!response.ok) {
        const error = await response.json().catch(() => ({}))
        setMessage({
          error: true,
          text: typeof error.detail === 'string' ? error.detail : 'Couldn’t save the interview.',
        })
        return
      }
      const saved: RecruiterInterview = await response.json()
      update(workspace => ({
        ...workspace,
        interviews: [...workspace.interviews.filter(interview => interview.id !== saved.id), saved]
          .sort((left, right) => Date.parse(left.starts_at) - Date.parse(right.starts_at)),
      }))
      setAction(null)
      setMessage({
        error: false,
        text: request.kind === 'invite' ? 'Invitation queued.' : 'Interview updated.',
      })
    } catch {
      setMessage({ error: true, text: 'Couldn’t confirm the change. Reload the interviews to check its status.' })
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  function reload() {
    setAction(null)
    setMessage(null)
    retry()
  }

  if (state.kind === 'loading') return <p role="status">Loading interviews…</p>
  if (state.kind === 'error') return <section className="staff-panel staff-workflow">
    <p role="alert">Couldn’t load interviews.</p>
    <button className="staff-button" type="button" onClick={reload}>Try again</button>
  </section>

  const workspace = state.data
  const freeRound = workspace.rounds.some(round =>
    !workspace.interviews.some(interview => interview.round_number === round.round_number && interview.status !== 'cancelled'),
  )
  return <section className="staff-panel staff-workflow" aria-label="Interview scheduling">
    <h2>Interviews</h2>
    <div className="staff-inline-actions">
      {workspace.can_schedule && freeRound && workspace.interviewers.length > 0
        && <button type="button" className="staff-button staff-button--primary" disabled={busy || action !== null}
          onClick={() => setAction({ kind: 'schedule' })}>Schedule interview</button>}
      <button type="button" className="staff-button" disabled={busy} onClick={reload}>Reload interviews</button>
    </div>
    {!workspace.can_schedule && <p>Scheduling requires a shortlisted applicant with a linked candidate account.</p>}
    {workspace.can_schedule && !workspace.rounds.length && <p>Set up interview rounds in the vacancy before scheduling.</p>}
    {workspace.can_schedule && !workspace.interviewers.length && <p>No active interviewers are available.</p>}
    {message && <p role={message.error ? 'alert' : 'status'}
      className={message.error ? 'staff-feedback staff-feedback--error' : 'staff-feedback'}>{message.text}</p>}
    {action && <InterviewActionForm workspace={workspace} action={action} busy={busy}
      onClose={() => setAction(null)} submit={(request, values) => void submit(request, values)} />}
    {!workspace.interviews.length && <p>No interviews booked.</p>}
    {workspace.interviews.map(interview => <InterviewCard key={interview.id} interview={interview}>
      <BookingInterviewPreparation key={interview.version}
        path={path + '/' + encodeURIComponent(interview.id)} token={accessToken} />
      <RecruiterEvaluationReview path={path + '/' + encodeURIComponent(interview.id) + '/evaluation'} token={accessToken} />
      {interview.notification_status && <p>Email status: {notifications[interview.notification_status]}</p>}
      {interview.failed_notification_kinds.length > 0 && <p>
        Failed email delivery: {Array.from(new Set(interview.failed_notification_kinds), kind => noticeNames[kind]).join(', ')}
      </p>}
      {interview.status !== 'cancelled' && Date.parse(interview.starts_at) > clock
        && <div className="staff-inline-actions">
          {workspace.can_schedule && interview.status === 'scheduled' && <button type="button" className="staff-button"
            disabled={action !== null} onClick={() => setAction({ kind: 'invite', interview })}>Send invitation</button>}
          {workspace.can_schedule && workspace.interviewers.length > 0 && <button type="button" className="staff-button"
            disabled={action !== null} onClick={() => setAction({ kind: 'reschedule', interview })}>Reschedule</button>}
          <button type="button" className="staff-button"
            disabled={action !== null} onClick={() => setAction({ kind: 'cancel', interview })}>Cancel interview</button>
        </div>}
    </InterviewCard>)}
  </section>
}
