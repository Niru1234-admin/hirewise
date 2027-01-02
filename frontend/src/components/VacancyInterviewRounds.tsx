import { useEffect, useId, useImperativeHandle, useRef, useState, type FormEvent, type Ref } from 'react'
import RoundInterviewMaterials from './RoundInterviewMaterials'
import { materialsPath } from './interviewPreparationApi'
import {
  requestInterviewRounds, roundTitleError, sameRounds, type InterviewPlan, type InterviewRound, type RoundKind,
} from './vacancyInterviewRoundsApi'

type RoundDetails = Omit<InterviewRound, 'round_number'>
type DraftRound = RoundDetails & { key: number }
type FieldErrors = Record<number, Partial<Record<keyof RoundDetails, string>>>
type Feedback =
  | { kind: 'loading' | 'ready' | 'saving' | 'saved' }
  | { kind: 'error'; message: string }

export type InterviewRoundsEditorHandle = { confirmLeave: () => boolean }

const fieldRejections = {
  title: 'Check the title for this round.',
  kind: 'Choose Interview or Practical assessment.',
  required: 'Choose Required or Optional.',
}

export default function VacancyInterviewRounds({
  vacancyId, accessToken, onSavingChange, ref,
}: {
  vacancyId: string
  accessToken: string
  onSavingChange: (saving: boolean) => void
  ref: Ref<InterviewRoundsEditorHandle>
}) {
  const editorId = useId()
  const [saved, setSaved] = useState<InterviewPlan | null>(null)
  const [rows, setRows] = useState<DraftRound[]>([])
  const [feedback, setFeedback] = useState<Feedback>({ kind: 'loading' })
  const [conflict, setConflict] = useState(false)
  const [errors, setErrors] = useState<FieldErrors>({})
  const [loadAttempt, setLoadAttempt] = useState(0)
  const [openedMaterials, setOpenedMaterials] = useState<number | null>(null)
  const lastLoadedAttempt = useRef(-1)
  const activeSave = useRef<AbortController | null>(null)
  const nextKey = useRef(0)
  const nextFocus = useRef<number | 'add' | null>(null)
  const addButton = useRef<HTMLButtonElement>(null)

  const dirty = saved !== null && !sameRounds(rows, saved.rounds)
  const clearing = dirty && rows.length === 0
  const loading = feedback.kind === 'loading'
  const saving = feedback.kind === 'saving'

  useImperativeHandle(ref, () => ({
    confirmLeave: () => !activeSave.current &&
      (!dirty || window.confirm('Discard your unsaved interview round changes?')),
  }), [dirty])

  useEffect(() => {
    if (!dirty) return
    function warnBeforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', warnBeforeUnload)
    return () => window.removeEventListener('beforeunload', warnBeforeUnload)
  }, [dirty])

  useEffect(() => {
    if (lastLoadedAttempt.current === loadAttempt) return
    const controller = new AbortController()
    void requestInterviewRounds(vacancyId, accessToken, controller.signal).then(result => {
      if (controller.signal.aborted) return
      lastLoadedAttempt.current = loadAttempt
      if (result.kind !== 'ready') {
        setFeedback({
          kind: 'error',
          message: result.kind === 'error' ? result.message : 'Could not load the interview rounds. Try again.',
        })
        return
      }
      setSaved(result.plan)
      setRows(result.plan.rounds.map(({ title, kind, required }) => ({ title, kind, required, key: nextKey.current++ })))
      setErrors({})
      setConflict(false)
      setFeedback({ kind: 'ready' })
    })
    return () => controller.abort()
  }, [accessToken, loadAttempt, vacancyId])

  useEffect(() => () => {
    if (activeSave.current) {
      activeSave.current.abort()
      onSavingChange(false)
    }
  }, [onSavingChange])

  useEffect(() => {
    const target = nextFocus.current
    nextFocus.current = null
    if (target === 'add') addButton.current?.focus()
    else if (target !== null) document.getElementById(editorId + '-title-' + target)?.focus()
  }, [editorId, errors, rows])

  function reload() {
    if (dirty && !window.confirm('Discard your unsaved changes and reload the latest interview rounds?')) return
    setFeedback({ kind: 'loading' })
    setLoadAttempt(attempt => attempt + 1)
  }

  function applyEdits(next: DraftRound[]) {
    setRows(next)
    if (feedback.kind === 'error' || feedback.kind === 'saved') setFeedback({ kind: 'ready' })
  }

  function addRound() {
    const key = nextKey.current++
    nextFocus.current = key
    applyEdits([...rows, { key, title: '', kind: 'interview', required: true }])
  }

  function editRound<Field extends keyof RoundDetails>(key: number, field: Field, value: RoundDetails[Field]) {
    applyEdits(rows.map(row => row.key === key ? { ...row, [field]: value } : row))
    if (errors[key]?.[field]) {
      setErrors({ ...errors, [key]: { ...errors[key], [field]: undefined } })
    }
  }

  function moveRound(index: number, offset: -1 | 1) {
    const destination = index + offset
    if (destination < 0 || destination >= rows.length) return
    const next = [...rows]
    const [row] = next.splice(index, 1)
    next.splice(destination, 0, row)
    nextFocus.current = row.key
    applyEdits(next)
  }

  function removeRound(index: number) {
    nextFocus.current = rows[index + 1]?.key ?? rows[index - 1]?.key ?? 'add'
    applyEdits(rows.filter((_, position) => position !== index))
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!saved || !dirty || loading || activeSave.current || conflict) return
    if (clearing && !window.confirm('Clear all saved interview rounds for this vacancy?')) return

    const rounds = rows.map(({ title, kind, required }, index) => ({
      round_number: index + 1, title: title.trim(), kind, required,
    }))
    const validation: FieldErrors = {}
    let firstInvalid: number | undefined
    rounds.forEach(({ title }, index) => {
      const message = roundTitleError(title)
      if (!message) return
      const { key } = rows[index]
      validation[key] = { title: message }
      firstInvalid ??= key
    })
    if (firstInvalid !== undefined) {
      nextFocus.current = firstInvalid
      setErrors(validation)
      setFeedback({ kind: 'error', message: 'Check the highlighted round titles.' })
      return
    }

    const controller = new AbortController()
    activeSave.current = controller
    setErrors({})
    setFeedback({ kind: 'saving' })
    onSavingChange(true)
    try {
      const result = await requestInterviewRounds(vacancyId, accessToken, controller.signal, {
        expected_version: saved.version, rounds,
      })
      if (controller.signal.aborted) return
      if (result.kind === 'ready') {
        setSaved(result.plan)
        setRows(result.plan.rounds.map(({ title, kind, required }, index) => ({ title, kind, required, key: rows[index].key })))
        setFeedback({ kind: 'saved' })
      } else if (result.kind === 'conflict') {
        setConflict(true)
        setFeedback({ kind: 'ready' })
      } else {
        const serverErrors: FieldErrors = {}
        for (const { index, field } of result.issues ?? []) {
          const { key } = rows[index]
          serverErrors[key] = { ...serverErrors[key], [field]: fieldRejections[field] }
        }
        setErrors(serverErrors)
        setFeedback({ kind: 'error', message: result.message })
      }
    } finally {
      activeSave.current = null
      if (!controller.signal.aborted) onSavingChange(false)
    }
  }

  return (
    <section className="staff-interview-rounds" aria-label="Interview round configuration">
      {loading && <p role="status">Loading interview rounds…</p>}
      {saving && <p role="status">Saving interview rounds…</p>}
      {feedback.kind === 'error' && <p className="staff-feedback staff-feedback--error" role="alert">{feedback.message}</p>}
      {feedback.kind === 'saved' && (
        <p className="staff-feedback" role="status">
          {rows.length === 0 ? 'Interview rounds cleared.' : 'Interview rounds saved.'}
        </p>
      )}
      {!saved && feedback.kind === 'error' && (
        <button type="button" className="staff-button" onClick={reload}>Try again</button>
      )}
      {conflict && (
        <div className="staff-interview-rounds__conflict">
          <p className="staff-feedback staff-feedback--error" role="alert">
            The saved interview rounds changed while you were editing. Your edits are still here. Reload the latest version before saving.
          </p>
          <button type="button" className="staff-button" disabled={loading} onClick={reload}>Reload latest version</button>
        </div>
      )}
      {saved && (
        <form className="staff-form" noValidate onSubmit={save}>
          {rows.length === 0 && (
            <p role="status">
              {clearing ? 'Saving will clear all interview rounds for this vacancy.' : 'No interview rounds configured.'}
            </p>
          )}
          <fieldset disabled={loading || saving} className="staff-interview-rounds__fields">
            <legend className="sr-only">Rounds in interview order</legend>
            {rows.map((row, index) => {
              const number = index + 1
              const titleId = editorId + '-title-' + row.key
              const rowErrors = errors[row.key]
              return (
                <fieldset className="staff-interview-rounds__row" key={row.key}>
                  <legend>Round {number}</legend>
                  <div className="staff-interview-rounds__title">
                    <label>
                      Title<span className="sr-only"> for round {number}</span>
                      <input id={titleId} value={row.title} required
                        aria-invalid={Boolean(rowErrors?.title)}
                        aria-describedby={rowErrors?.title ? titleId + '-error' : undefined}
                        onChange={event => editRound(row.key, 'title', event.target.value)} />
                    </label>
                    {rowErrors?.title && <span id={titleId + '-error'} className="staff-interview-rounds__field-error">{rowErrors.title}</span>}
                  </div>
                  <div>
                    <label>
                      Type<span className="sr-only"> for round {number}</span>
                      <select value={row.kind}
                        aria-invalid={Boolean(rowErrors?.kind)}
                        aria-describedby={rowErrors?.kind ? titleId + '-kind-error' : undefined}
                        onChange={event => editRound(row.key, 'kind', event.target.value as RoundKind)}>
                        <option value="interview">Interview</option>
                        <option value="practical_assessment">Practical assessment</option>
                      </select>
                    </label>
                    {rowErrors?.kind && <span id={titleId + '-kind-error'} className="staff-interview-rounds__field-error">{rowErrors.kind}</span>}
                  </div>
                  <div>
                    <label>
                      Requirement<span className="sr-only"> for round {number}</span>
                      <select value={row.required ? 'required' : 'optional'}
                        aria-invalid={Boolean(rowErrors?.required)}
                        aria-describedby={rowErrors?.required ? titleId + '-required-error' : undefined}
                        onChange={event => editRound(row.key, 'required', event.target.value === 'required')}>
                        <option value="required">Required</option>
                        <option value="optional">Optional</option>
                      </select>
                    </label>
                    {rowErrors?.required && <span id={titleId + '-required-error'} className="staff-interview-rounds__field-error">{rowErrors.required}</span>}
                  </div>
                  <div className="staff-inline-actions staff-interview-rounds__actions">
                    <button type="button" className="staff-button" aria-label={`Move round ${number} up`}
                      disabled={index === 0} onClick={() => moveRound(index, -1)}>Move up</button>
                    <button type="button" className="staff-button" aria-label={`Move round ${number} down`}
                      disabled={index === rows.length - 1} onClick={() => moveRound(index, 1)}>Move down</button>
                    <button type="button" className="staff-button" aria-label={`Remove round ${number}`}
                      onClick={() => removeRound(index)}>Remove</button>
                  </div>
                </fieldset>
              )
            })}
            <div className="staff-inline-actions">
              <button type="button" className="staff-button" ref={addButton} onClick={addRound}>Add interview round</button>
              {(rows.length > 0 || dirty) && (
                <button type="submit" className="staff-button staff-button--primary"
                  disabled={!dirty || conflict}>{saving ? 'Saving…' : 'Save interview rounds'}</button>
              )}
            </div>
          </fieldset>
        </form>
      )}
      {saved && saved.rounds.length > 0 && <section className="staff-form staff-divider" aria-label="Round preparation">
        <h3>Round preparation</h3>
        {saved.rounds.map(round => <div key={saved.version + '-' + round.round_number}>
          <button type="button" className="staff-button"
            aria-expanded={openedMaterials === round.round_number}
            disabled={loading || saving || conflict}
            onClick={() => setOpenedMaterials(openedMaterials === round.round_number ? null : round.round_number)}>
            Prepare round {round.round_number} · {round.title}
          </button>
          {openedMaterials === round.round_number && <RoundInterviewMaterials
            path={materialsPath(vacancyId, saved.version, round.round_number)} token={accessToken} />}
        </div>)}
      </section>}
    </section>
  )
}
