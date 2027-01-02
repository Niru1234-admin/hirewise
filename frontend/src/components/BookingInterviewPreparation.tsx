import { useState, type FormEvent } from 'react'
import { InterviewQuestions } from './InterviewQuestionFields'
import RoundInterviewMaterials, { ApprovedMaterialsSummary } from './RoundInterviewMaterials'
import {
  newQuestion, PreparationError, preparationRequest, type ApprovedMaterials, type BookingPreparation,
  type FollowUpWorkspace, type Question, type Release,
} from './interviewPreparationApi'
import { useCandidateResource } from './useCandidateResource'

type CandidateFact = {
  id: string
  criterion_id: string
  status: 'demonstrated' | 'uncertain'
  text: string
}

function FollowUpsAndRelease({ initial, booking, materials, path, token, onRelease }: {
  initial: FollowUpWorkspace
  booking: BookingPreparation
  materials: ApprovedMaterials
  path: string
  token: string
  onRelease: () => void
}) {
  const [workspace, setWorkspace] = useState(initial)
  const [questions, setQuestions] = useState<Question[] | null>(initial.draft?.questions ?? null)
  const [startManual, setStartManual] = useState(false)
  const [facts, setFacts] = useState<CandidateFact[]>([])
  const [reason, setReason] = useState('')
  const [selection, setSelection] = useState(
    booking.release?.materials_version_id === materials.id ? booking.released_follow_ups?.version_id ?? '' : '',
  )
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const { draft, latest_approval: latest } = workspace
  const dirty = questions !== (draft?.questions ?? null)
  const choice = latest && !latest.suppressed && latest.draft_revision === draft?.revision ? latest : null
  const followUpId = selection && (selection === choice?.id || selection === booking.released_follow_ups?.version_id)
    ? selection : null
  const unchanged = booking.release?.materials_version_id === materials.id && booking.release?.follow_up_version_id === followUpId

  async function run(task: () => Promise<void>) {
    if (busy) return
    setError('')
    setNotice('')
    setBusy(true)
    try {
      await task()
    } catch (failure) {
      if (failure instanceof PreparationError && failure.code === 'ai_consent_required') {
        const suppress = <T extends { source: string }>(item: T) =>
          item.source === 'ollama' ? { ...item, questions: null, suppressed: true } : item
        setWorkspace(previous => ({
          ...previous, ai_allowed: false,
          draft: previous.draft && suppress(previous.draft),
          latest_approval: previous.latest_approval && suppress(previous.latest_approval),
          versions: previous.versions.map(suppress),
        }))
        if (draft?.source === 'ollama' && !startManual) setQuestions(null)
        setFacts([])
        setSelection('')
      }
      setError(failure instanceof Error ? failure.message : 'Couldn’t complete this action.')
    } finally {
      setBusy(false)
    }
  }

  function mutate(action: 'draft' | 'generate' | 'approve', extra: object, message: string) {
    void run(async () => {
      const result = await preparationRequest<FollowUpWorkspace>(path + '/follow-ups/' + action, token,
        action === 'draft' ? 'PUT' : 'POST', {
          materials_version_id: materials.id, expected_revision: draft?.revision ?? 0,
          expected_preparation_revision: booking.preparation_revision, ...extra,
        })
      setWorkspace(result)
      setQuestions(result.draft?.questions ?? null)
      setStartManual(false)
      setNotice(message)
      if (action === 'generate') setFacts([])
      if (action === 'approve') setSelection(result.latest_approval?.id ?? '')
    })
  }

  function updateFact(id: string, changes: Partial<Omit<CandidateFact, 'id'>>) {
    setFacts(previous => previous.map(fact => fact.id === id ? { ...fact, ...changes } : fact))
  }

  function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const evidence = facts.map(({ criterion_id, status, text }) => ({ criterion_id, status, text: text.trim() }))
    if (evidence.some(fact => !fact.text)) {
      setError('Enter evidence for each fact or remove the blank entry.')
      return
    }
    if (questions && !window.confirm('Replace the current follow-up draft with generated questions?')) return
    mutate('generate', {
      candidate_evidence: {
        interview_id: booking.booking.id, application_id: booking.booking.application_id, facts: evidence,
      },
    }, 'Generated a follow-up draft for review.')
  }

  function saveQuestions(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!questions) return
    if (questions.some(question => !question.criterion_ids.length)) {
      setError('Link each follow-up to at least one criterion.')
      return
    }
    mutate('draft', { questions, start_manual: startManual }, 'Follow-up draft saved.')
  }

  function release(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void run(async () => {
      await preparationRequest<Release>(path + '/materials/release', token, 'POST', {
        expected_interview_version: booking.booking.interview_version,
        expected_preparation_revision: booking.preparation_revision,
        materials_version_id: materials.id, follow_up_version_id: followUpId, reason: reason.trim() || null,
      })
      onRelease()
    })
  }

  return <div className="staff-form">
    <h4>Candidate follow-ups</h4>
    {!workspace.ai_allowed && <p>Personalized AI is unavailable. Use manual follow-ups or release the shared materials.</p>}
    {draft?.suppressed && <p>AI-derived draft content is hidden because its consent is no longer current.</p>}
    {booking.can_release && <>
      <div className="staff-inline-actions">
        {(!questions || draft?.source === 'ollama') && <button type="button" className="staff-button" disabled={busy}
          onClick={() => {
            if (questions && !window.confirm('Start a fresh manual follow-up draft?')) return
            setStartManual(true)
            setQuestions([newQuestion(materials.criteria)])
          }}>Start manual follow-ups</button>}
      </div>
      {workspace.ai_allowed && <form className="staff-form" onSubmit={generate}>
        <p>Use demonstrated evidence only when you have verified what this candidate did on the specific task.
          Leave a criterion without evidence to generate a neutral question. Remove names, contact details,
          raw CV text and sensitive information.</p>
        {facts.map((fact, index) => <fieldset key={fact.id} className="staff-form" disabled={busy}>
          <legend>Candidate evidence {index + 1}</legend>
          <label>Approved criterion
            <select value={fact.criterion_id} onChange={event => updateFact(fact.id, { criterion_id: event.target.value })}>
              {materials.criteria.map(criterion => <option key={criterion.id} value={criterion.id}>{criterion.label}</option>)}
            </select>
          </label>
          <label>Evidence status
            <select value={fact.status} onChange={event => updateFact(fact.id, {
              status: event.target.value === 'demonstrated' ? 'demonstrated' : 'uncertain',
            })}>
              <option value="uncertain">Uncertain</option>
              <option value="demonstrated">Verified and demonstrated</option>
            </select>
          </label>
          <label>Candidate fact
            <textarea rows={2} value={fact.text} maxLength={500} required
              onChange={event => updateFact(fact.id, { text: event.target.value })} />
          </label>
          <button type="button" className="staff-button" aria-label={'Remove evidence ' + (index + 1)}
            onClick={() => setFacts(previous => previous.filter(item => item.id !== fact.id))}>Remove evidence</button>
        </fieldset>)}
        <div className="staff-inline-actions">
          <button type="button" className="staff-button" disabled={busy || facts.length >= 6}
            onClick={() => setFacts(previous => [...previous, {
              id: crypto.randomUUID(), criterion_id: materials.criteria[0].id, status: 'uncertain', text: '',
            }])}>Add candidate evidence</button>
          <button type="submit" className="staff-button" disabled={busy}>Generate follow-ups</button>
        </div>
      </form>}
      {questions && <form className="staff-form" onSubmit={saveQuestions}>
        <fieldset className="staff-form" disabled={busy}>
          <legend>Follow-up draft</legend>
          <InterviewQuestions questions={questions} criteria={materials.criteria} onChange={setQuestions} limit={8} label="Follow-up" />
          <div className="staff-inline-actions">
            <button type="submit" className="staff-button staff-button--primary" disabled={!dirty}>Save follow-up draft</button>
            <button type="button" className="staff-button" disabled={dirty || !draft || Boolean(choice)}
              onClick={() => mutate('approve', {}, 'Follow-ups approved.')}>Approve follow-ups</button>
          </div>
        </fieldset>
      </form>}
    </>}
    {workspace.versions.length > 0 && <details>
      <summary>Follow-up approval history</summary>
      <ul>{workspace.versions.map(version => <li key={version.id}>
        Version {version.version}
        {version.suppressed ? <p>AI-derived content hidden.</p>
          : <ol>{version.questions?.map(question => <li key={question.id}>{question.text}</li>)}</ol>}
      </li>)}</ul>
    </details>}
    {booking.can_release && <form className="staff-form staff-divider" onSubmit={release}>
      <h4>Release to this interview</h4>
      <label>Approved follow-ups to include
        <select value={followUpId ?? ''} disabled={busy} onChange={event => setSelection(event.target.value)}>
          <option value="">Shared materials only</option>
          {choice && <option value={choice.id}>Approved follow-ups v{choice.version}</option>}
          {booking.released_follow_ups && booking.release?.materials_version_id === materials.id
            && booking.released_follow_ups.version_id !== choice?.id &&
            <option value={booking.released_follow_ups.version_id}>
              Currently released follow-ups v{booking.released_follow_ups.version}
            </option>}
        </select>
      </label>
      {booking.release && !unchanged && <label>Reason for replacing materials
        <textarea rows={2} required maxLength={500} value={reason} disabled={busy}
          onChange={event => setReason(event.target.value)} />
      </label>}
      <div className="staff-inline-actions">
        <button type="submit" className="staff-button staff-button--primary" disabled={busy || unchanged || dirty}
        >{booking.release ? 'Replace released materials' : 'Release approved materials'}</button>
      </div>
    </form>}
    {notice && <p role="status" className="staff-feedback">{notice}</p>}
    {error && <p role="alert" className="staff-feedback staff-feedback--error">{error}</p>}
  </div>
}

function FollowUpPanel({ booking, materials, path, token, onRelease }: {
  booking: BookingPreparation
  materials: ApprovedMaterials
  path: string
  token: string
  onRelease: () => void
}) {
  const resource = useCandidateResource<FollowUpWorkspace>(
    path + '/follow-ups?materials_version_id=' + encodeURIComponent(materials.id), token,
  )
  if (resource.state.kind === 'loading') return <p role="status">Loading follow-ups…</p>
  if (resource.state.kind === 'error') return <div>
    <p role="alert">Couldn’t load follow-ups.</p>
    <button type="button" className="staff-button" onClick={resource.retry}>Try again</button>
  </div>
  return <FollowUpsAndRelease initial={resource.state.data} booking={booking} materials={materials}
    path={path} token={token} onRelease={onRelease} />
}

function ReadyBooking({ data, path, token, reload, onRelease }: {
  data: BookingPreparation
  path: string
  token: string
  reload: () => void
  onRelease: () => void
}) {
  const [selected, setSelected] = useState(data.released_materials?.id ?? data.available_materials?.id ?? '')
  const [editRound, setEditRound] = useState(false)
  const options = [data.released_materials, data.available_materials].filter(
    (item, index) => item && (index === 0 || item.id !== data.released_materials?.id),
  )
  const materials = options.find(item => item?.id === selected)
  const vacancyPath = path.split('/applicants/')[0]
  const roundPath = vacancyPath + '/interview-plans/' + data.booking.plan_version + '/rounds/' + data.booking.round_number + '/materials'
  return <div className="staff-form">
    {data.release ? <p>Released materials v{data.released_materials?.version} · Preparation revision {data.preparation_revision}</p>
      : <p>Materials pending release.</p>}
    {!data.can_release && <p>Preparation is closed for this booking.</p>}
    <div className="staff-inline-actions">
      <button type="button" className="staff-button" onClick={reload}>Reload preparation</button>
      <button type="button" className="staff-button" aria-expanded={editRound}
        onClick={() => setEditRound(!editRound)}>Shared materials for this round</button>
    </div>
    {editRound && <RoundInterviewMaterials path={roundPath} token={token} />}
    {data.round_materials_status === 'needs_approval' && <p>The round has edits awaiting approval.</p>}
    {options.length > 1 && <label>Shared materials version
      <select value={selected} onChange={event => setSelected(event.target.value)}>
        {options.map(item => item && <option key={item.id} value={item.id}>
          Materials v{item.version} · Rubric v{item.rubric_version}
        </option>)}
      </select>
    </label>}
    {materials && <>
      <details><summary>View approved shared materials</summary><ApprovedMaterialsSummary version={materials} /></details>
      <FollowUpPanel key={data.booking.id + ':' + materials.id}
        booking={data} materials={materials} path={path} token={token} onRelease={onRelease} />
    </>}
    {data.release_history.length > 0 && <details>
      <summary>Release history</summary>
      <ul>{data.release_history.map(event => <li key={event.revision}>
        Revision {event.revision} · <time dateTime={event.released_at}>{new Date(event.released_at).toLocaleString()}</time>
        {event.reason && <p>{event.reason}</p>}
      </li>)}</ul>
    </details>}
  </div>
}

export default function BookingInterviewPreparation({ path, token }: { path: string; token: string }) {
  const [opened, setOpened] = useState(false)
  const [released, setReleased] = useState(false)
  return <details className="staff-divider" onToggle={event => {
    if (event.currentTarget.open) setOpened(true)
  }}>
    <summary>Interview preparation</summary>
    {released && <p role="status" className="staff-feedback">Approved materials released.</p>}
    {opened && <BookingLoader path={path} token={token} onRelease={() => setReleased(true)} />}
  </details>
}

function BookingLoader({ path, token, onRelease }: { path: string; token: string; onRelease: () => void }) {
  const { state, retry } = useCandidateResource<BookingPreparation>(path + '/materials', token)
  if (state.kind === 'loading') return <p role="status">Loading preparation…</p>
  if (state.kind === 'error') return <div>
    <p role="alert">Couldn’t load interview preparation.</p>
    <button type="button" className="staff-button" onClick={retry}>Try again</button>
  </div>
  return <ReadyBooking data={state.data} path={path} token={token} reload={retry} onRelease={() => {
    onRelease()
    retry()
  }} />
}
