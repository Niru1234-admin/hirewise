import { useEffect, useRef, useState, type FormEvent } from 'react'
import type { EvaluationEntry, InterviewEvaluationWorkspace, SaveInterviewEvaluation } from './interviewEvaluationContract'
import { PreparationError, preparationRequest, type Score } from './interviewPreparationApi'

type Feedback = { text: string; error?: boolean }
type Loaded = { kind: 'loaded'; data: InterviewEvaluationWorkspace; entries: EvaluationEntry[]; feedback?: Feedback }
type Workspace = Loaded | { kind: 'loading' } | { kind: 'error'; message: string }

function savedEntries(data: InterviewEvaluationWorkspace): EvaluationEntry[] {
  return data.evaluation?.entries ?? data.materials?.criteria.map(({ id }) => ({
    criterion_id: id, score: null, notes: '',
  })) ?? []
}

function loaded(data: InterviewEvaluationWorkspace, feedback?: Feedback): Loaded {
  return { kind: 'loaded', data, entries: savedEntries(data), feedback }
}

function entryChanged(entry: EvaluationEntry, previous: EvaluationEntry) {
  return entry.score !== previous.score || entry.notes !== previous.notes
}

function accessLost(error: unknown) {
  return error instanceof PreparationError && error.status !== undefined && [401, 403, 404].includes(error.status)
}

function requestError(error: unknown) {
  return error instanceof PreparationError ? error.message : 'Couldn’t load the evaluation. Try again.'
}

function EvaluationWorkspace({ interviewId, token, onAccessLost, onDirtyChange }: {
  interviewId: string
  token: string
  onAccessLost: (id: string) => void
  onDirtyChange: (dirty: boolean) => void
}) {
  const path = '/api/staff/interviewer/interviews/' + encodeURIComponent(interviewId) + '/evaluation'
  const [state, setState] = useState<Workspace>({ kind: 'loading' })
  const [saving, setSaving] = useState(false)
  const [showErrors, setShowErrors] = useState(false)
  const active = useRef<AbortController | null>(null)
  const saved = state.kind === 'loaded' ? savedEntries(state.data) : []
  const dirty = state.kind === 'loaded' && state.entries.some((entry, index) => entryChanged(entry, saved[index]))

  useEffect(() => {
    const controller = new AbortController()
    active.current = controller
    void preparationRequest<InterviewEvaluationWorkspace>(path, token, 'GET', undefined, controller.signal)
      .then(data => { if (!controller.signal.aborted) setState(loaded(data)) })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setState({ kind: 'error', message: requestError(error) })
        if (accessLost(error)) onAccessLost(interviewId)
      })
    return () => active.current?.abort()
  }, [interviewId, onAccessLost, path, token])

  useEffect(() => {
    onDirtyChange(dirty)
    if (!dirty) return
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty, onDirtyChange])

  function beginRequest() {
    active.current?.abort()
    const controller = new AbortController()
    active.current = controller
    return controller
  }

  async function reload(controller: AbortController, previous?: Loaded, conflict?: string) {
    setState({ kind: 'loading' })
    setShowErrors(false)
    try {
      const data = await preparationRequest<InterviewEvaluationWorkspace>(path, token, 'GET', undefined, controller.signal)
      if (controller.signal.aborted) return
      const current = loaded(data)
      if (previous && data.permissions.can_save && data.assignment_revision === previous.data.assignment_revision
        && data.materials?.id === previous.data.materials?.id) {
        const base = savedEntries(previous.data)
        const entries = current.entries.map((entry, index) =>
          entryChanged(previous.entries[index], base[index]) ? previous.entries[index] : entry)
        setState({ ...current, entries,
          feedback: { text: 'The evaluation changed. Your edits are still here. Review them before saving again.', error: true } })
      } else {
        setState({ ...current, feedback: conflict ? { text: conflict, error: true } : undefined })
      }
    } catch (error) {
      if (controller.signal.aborted) return
      setState({ kind: 'error', message: requestError(error) })
      if (accessLost(error)) onAccessLost(interviewId)
    }
  }

  function edit(index: number, update: Partial<Pick<EvaluationEntry, 'score' | 'notes'>>) {
    setState(previous => previous.kind === 'loaded' ? {
      ...previous, entries: previous.entries.map((entry, position) => index === position ? { ...entry, ...update } : entry),
    } : previous)
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (state.kind !== 'loaded' || !state.data.materials || saving || !state.data.permissions.can_save) return
    if (state.entries.some(entry => entry.score !== null && !entry.notes.trim())) {
      setShowErrors(true)
      setState({ ...state, feedback: { text: 'Add supporting notes for every scored criterion.', error: true } })
      return
    }
    const controller = beginRequest()
    setSaving(true)
    setShowErrors(false)
    const body: SaveInterviewEvaluation = {
      expected_interview_version: state.data.interview_version,
      expected_assignment_revision: state.data.assignment_revision,
      expected_preparation_revision: state.data.preparation_revision,
      expected_evaluation_revision: state.data.evaluation?.revision ?? 0,
      materials_version_id: state.data.materials.id,
      entries: state.entries,
    }
    try {
      const data = await preparationRequest<InterviewEvaluationWorkspace>(path, token, 'PUT', body, controller.signal)
      if (!controller.signal.aborted) setState(loaded(data, { text: 'Evaluation draft saved.' }))
    } catch (error) {
      if (controller.signal.aborted) return
      if (accessLost(error)) {
        setState({ kind: 'error', message: 'This interview is no longer available to you.' })
        onAccessLost(interviewId)
      } else if (error instanceof PreparationError && error.status === 409) {
        await reload(controller, state, error.message)
      } else {
        setState({ ...state, feedback: { text: error instanceof PreparationError
          ? error.message : 'Couldn’t save the evaluation. Try again.', error: true } })
      }
    } finally {
      if (!controller.signal.aborted) setSaving(false)
    }
  }

  if (state.kind === 'loading') return <p role="status">Loading evaluation…</p>
  const reloadButton = <button type="button" className="staff-button" disabled={saving}
    onClick={() => {
      if (!dirty || window.confirm('Reload the saved evaluation and discard unsaved edits?')) void reload(beginRequest())
    }}>Reload evaluation</button>
  if (state.kind === 'error') return <div className="staff-form">
    <p role="alert" className="staff-feedback staff-feedback--error">{state.message}</p>
    <div>{reloadButton}</div>
  </div>

  const { data, feedback } = state
  const materials = data.materials
  return <div className="staff-form">
    <div className="staff-inline-actions">{reloadButton}</div>
    {data.materials_state === 'not_prepared' && <p>Materials pending</p>}
    {data.materials_state === 'unavailable' && <p>Evaluation unavailable.</p>}
    {materials && <>
      <section className="staff-form" aria-label="Released interview materials">
        <h4>Released questions and rubric</h4>
        <p>Materials v{materials.version} · Rubric v{materials.rubric_version}</p>
        <ol>{materials.questions.map(question => <li key={question.id}>{question.text}</li>)}</ol>
        {data.follow_ups && <div>
          <h5>Released follow-ups</h5>
          <ol>{data.follow_ups.questions.map(question => <li key={question.id}>{question.text}</li>)}</ol>
        </div>}
      </section>
      {!data.permissions.can_save && <p>Draft scoring is available once the candidate is invited.</p>}
      <form aria-label="Draft evaluation" className="staff-form" onSubmit={save} noValidate>
        {materials.criteria.map((criterion, index) => {
          const entry = state.entries[index]
          const notesInvalid = showErrors && entry.score !== null && !entry.notes.trim()
          const notesErrorId = 'notes-error-' + interviewId + '-' + criterion.id
          return <fieldset key={criterion.id} className="staff-form staff-divider" disabled={saving || !data.permissions.can_save}>
            <legend>{criterion.label}</legend>
            <p>{criterion.description}</p>
            <details>
              <summary>Score descriptors</summary>
              <ol start={0}>{criterion.anchors.map(anchor => <li key={anchor.value}>{anchor.descriptor}</li>)}</ol>
            </details>
            {data.permissions.can_save && <>
              <label>Score for {criterion.label}
                <select value={entry.score ?? ''} onChange={event => edit(index, {
                  score: event.target.value === '' ? null : Number(event.target.value) as Score,
                })}>
                  <option value="">Unanswered</option>
                  {criterion.anchors.map(anchor => <option key={anchor.value} value={anchor.value}>
                    {anchor.value} · {anchor.descriptor}
                  </option>)}
                </select>
              </label>
              <label>Notes for {criterion.label}
                <textarea value={entry.notes} rows={3} maxLength={2000} required={entry.score !== null}
                  aria-invalid={notesInvalid || undefined} aria-describedby={notesInvalid ? notesErrorId : undefined}
                  onChange={event => edit(index, { notes: event.target.value })} />
              </label>
              {notesInvalid && <p id={notesErrorId}>Add notes for {criterion.label}.</p>}
            </>}
          </fieldset>
        })}
        {data.permissions.can_save && <div className="staff-inline-actions">
          <button className="staff-button staff-button--primary" type="submit" disabled={!dirty || saving}>
            {saving ? 'Saving…' : 'Save evaluation draft'}
          </button>
          {dirty && <p role="status">Unsaved changes</p>}
        </div>}
      </form>
    </>}
    {feedback && <p role={feedback.error ? 'alert' : 'status'}
      className={'staff-feedback' + (feedback.error ? ' staff-feedback--error' : '')}>{feedback.text}</p>}
  </div>
}

export default function InterviewEvaluation(props: {
  interviewId: string
  token: string
  onAccessLost: (id: string) => void
}) {
  const [opened, setOpened] = useState(false)
  const dirty = useRef(false)
  function trackEdits(value: boolean) {
    dirty.current = value
  }
  return <details className="staff-divider" onToggle={event => {
    const open = event.currentTarget.open
    if (!open) dirty.current = false
    setOpened(open)
  }}>
    <summary onClick={event => {
      if (opened && dirty.current && !window.confirm('Close the evaluation and discard unsaved edits?')) event.preventDefault()
    }}>Interview evaluation</summary>
    {opened && <EvaluationWorkspace key={props.interviewId} {...props} onDirtyChange={trackEdits} />}
  </details>
}
