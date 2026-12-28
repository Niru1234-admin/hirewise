import { useEffect, useId, useRef, useState, type FormEvent } from 'react'

type Priority = 'must_have' | 'nice_to_have'
type SkillChoice = { name: string; priority: Priority }
type EditorRow = SkillChoice & { id: number; weight: string }

export type CriteriaDraft = {
  id: string
  revision?: number
  edited?: boolean
  criteria: (SkillChoice & { source_excerpt: string; weight_bps?: number | null })[]
}

export type RevisionedCriteriaDraft = CriteriaDraft & { revision: number }

type SaveState =
  | { kind: 'ready' | 'saving' }
  | { kind: 'error' | 'conflict'; message: string }

const maxSkills = 16
const maxNameLength = 80
const inputClass = 'block w-full min-w-0 rounded-md border p-2 text-sm focus-visible:outline-2'
const buttonClass =
  'rounded-md border px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50'
const saveErrors: Partial<Record<number, string>> = {
  401: 'Your session expired. Sign in again.',
  403: 'This account does not have recruiter access.',
  404: 'This vacancy is unavailable to your account.',
  422: 'Use 1 to 16 distinct job-related skill names, without duplicate aliases or personal attributes.',
}
const defaultSaveError = 'Could not save the draft. Try again.'

function initialWeights(criteria: CriteriaDraft['criteria']) {
  if (criteria.every(skill => skill.weight_bps != null)) {
    return criteria.map(skill => skill.weight_bps ?? 0)
  }
  const points = criteria.map(skill => skill.priority === 'must_have' ? 2 : 1)
  const total = points.reduce((sum, value) => sum + value, 0)
  const weights = points.map(value => Math.floor(value * 10000 / total))
  const remaining = 10000 - weights.reduce((sum, value) => sum + value, 0)
  const order = points.map((value, index) => ({ index, remainder: (value * 10000) % total }))
    .sort((left, right) => right.remainder - left.remainder)
  for (const { index } of order.slice(0, remaining)) weights[index] += 1
  return weights
}

function readWeight(value: string): number {
  if (!/^\d{1,3}(?:\.\d{1,2})?$/.test(value)) return NaN
  const [whole, decimals = ''] = value.split('.')
  return Number(whole) * 100 + Number(decimals.padEnd(2, '0'))
}

function normalizedName(name: string) {
  return name.normalize('NFKC').trim().replace(/\s+/gu, ' ').toLowerCase()
}

export default function VacancyCriteriaEditor({
  draft,
  path,
  accessToken,
  onSave,
  onCancel,
  onReload,
}: {
  draft: RevisionedCriteriaDraft | null
  path: string
  accessToken: string
  onSave: (draft: CriteriaDraft) => void
  onCancel: () => void
  onReload: () => void
}) {
  const headingId = useId()
  const heading = useRef<HTMLHeadingElement>(null)
  const addButton = useRef<HTMLButtonElement>(null)
  const activeSave = useRef<AbortController | null>(null)
  const [target] = useState(() => draft && ({ draft_id: draft.id, expected_revision: draft.revision }))
  const [rows, setRows] = useState<EditorRow[]>(() => {
    if (!draft) return [{ id: 0, name: '', priority: 'must_have', weight: '100.00' }]
    const weights = initialWeights(draft.criteria)
    return draft.criteria.map(({ name, priority }, id) => ({ id, name, priority, weight: (weights[id] / 100).toFixed(2) }))
  })
  const nextId = useRef(draft?.criteria.length ?? 1)
  const rowToFocus = useRef<number | 'add' | null>(null)
  const [state, setState] = useState<SaveState>({ kind: 'ready' })
  const saving = state.kind === 'saving'
  const weightTotal = rows.reduce((total, row) => total + readWeight(row.weight), 0)

  useEffect(() => {
    heading.current?.focus()
    return () => activeSave.current?.abort()
  }, [])

  useEffect(() => {
    const row = rowToFocus.current
    rowToFocus.current = null
    if (row === 'add') addButton.current?.focus()
    else if (row !== null) document.getElementById(headingId + '-skill-' + row)?.focus()
  }, [headingId, rows])

  function updateRow(id: number, change: Partial<Omit<EditorRow, 'id'>>) {
    setRows(current => current.map(row => row.id === id ? { ...row, ...change } : row))
    if (state.kind === 'error') setState({ kind: 'ready' })
  }

  function addSkill() {
    if (rows.length >= maxSkills) return
    const id = nextId.current++
    rowToFocus.current = id
    setRows(current => [...current, { id, name: '', priority: 'nice_to_have', weight: '0.00' }])
    if (state.kind === 'error') setState({ kind: 'ready' })
  }

  function removeSkill(index: number) {
    rowToFocus.current = rows[index + 1]?.id ?? rows[index - 1]?.id ?? 'add'
    setRows(current => current.filter((_, position) => position !== index))
    if (state.kind === 'error') setState({ kind: 'ready' })
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (activeSave.current || state.kind === 'conflict') return

    if (weightTotal !== 10000) {
      setState({ kind: 'error', message: 'Enter non-negative weights with up to two decimal places totaling 100.00%.' })
      return
    }
    const criteria = rows.map(({ name, priority, weight }) => ({
      name: name.trim(), priority, weight_bps: readWeight(weight),
    }))
    if (criteria.some(({ name }) => [...name].length > maxNameLength)) {
      setState({ kind: 'error', message: 'Keep skill names to 80 characters or fewer.' })
      return
    }
    const names = criteria.map(skill => normalizedName(skill.name))
    if (criteria.length === 0 || names.some(name => !/[\p{L}\p{N}]/u.test(name))) {
      setState({ kind: 'error', message: 'Enter a name with a letter or number for each skill.' })
      return
    }
    if (new Set(names).size !== names.length) {
      setState({ kind: 'error', message: 'List each skill once across both priorities.' })
      return
    }

    const controller = new AbortController()
    activeSave.current = controller
    setState({ kind: 'saving' })
    try {
      const response = await fetch(target ? path : path + '/manual', {
        method: target ? 'PATCH' : 'POST',
        headers: {
          Authorization: 'Bearer ' + accessToken,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ ...target, criteria }),
        cache: 'no-store',
        signal: controller.signal,
      })
      if (controller.signal.aborted) return
      if (response.status === 409) {
        setState({
          kind: 'conflict',
          message: 'The saved draft or vacancy description changed. Copy any edits you want to keep before reloading.',
        })
        return
      }
      if (!response.ok) {
        setState({ kind: 'error', message: saveErrors[response.status] ?? defaultSaveError })
        return
      }
      const result: { status: string; draft: CriteriaDraft | null } = await response.json()
      if (controller.signal.aborted) return
      if (result.status === 'drafted' && result.draft) onSave(result.draft)
      else setState({ kind: 'error', message: defaultSaveError })
    } catch {
      if (!controller.signal.aborted) setState({ kind: 'error', message: defaultSaveError })
    } finally {
      if (activeSave.current === controller) activeSave.current = null
    }
  }

  return (
    <form aria-labelledby={headingId} onSubmit={save} className="space-y-3">
      <h4 id={headingId} ref={heading} tabIndex={-1} className="font-medium">{target ? 'Edit draft' : 'Create criteria manually'}</h4>
      <p className="text-sm">
        Enter one job-related skill per row. Weights must total 100.00%. Equivalent names such as Kubernetes and K8s count as one skill.
      </p>
      <fieldset disabled={saving} className="min-w-0 space-y-3">
        <legend className="sr-only">Screening skills</legend>
        {rows.map((row, index) => (
          <div
            key={row.id}
            className="grid min-w-0 items-end gap-2 rounded-md border p-3 staff-skill-editor"
          >
            <label className="min-w-0 text-sm">
              Skill name<span className="sr-only"> {index + 1}</span>
              <input
                id={headingId + '-skill-' + row.id}
                type="text"
                value={row.name}
                required
                className={inputClass}
                onChange={event => updateRow(row.id, { name: event.target.value })}
              />
            </label>
            <label className="min-w-0 text-sm">
              Priority<span className="sr-only"> for skill {index + 1}</span>
              <select
                value={row.priority}
                className={inputClass}
                onChange={event => updateRow(row.id, { priority: event.target.value as Priority })}
              >
                <option value="must_have">Must-have</option>
                <option value="nice_to_have">Nice-to-have</option>
              </select>
            </label>
            <label className="min-w-0 text-sm">
              Weight (%)<span className="sr-only"> for skill {index + 1}</span>
              <input type="text" inputMode="decimal" required className={inputClass}
                value={row.weight} onChange={event => updateRow(row.id, { weight: event.target.value })} />
            </label>
            <button
              type="button"
              className={buttonClass}
              aria-label={'Remove skill ' + (index + 1)}
              onClick={() => removeSkill(index)}
            >
              Remove
            </button>
          </div>
        ))}
        <button
          type="button"
          ref={addButton}
          className={buttonClass}
          disabled={rows.length >= maxSkills}
          onClick={addSkill}
        >
          Add skill
        </button>
      </fieldset>
      <p className="text-sm" aria-live="polite">Total weight {Number.isFinite(weightTotal) ? (weightTotal / 100).toFixed(2) + '%' : 'unavailable'}</p>
      {rows.length === 0 && <p role="status" className="text-sm">Add at least one skill to save the draft.</p>}
      {(state.kind === 'error' || state.kind === 'conflict') && <p role="alert">{state.message}</p>}
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          className={buttonClass + ' staff-button--primary'}
          disabled={saving || rows.length === 0 || state.kind === 'conflict'}
        >
          {saving ? 'Saving…' : 'Save draft'}
        </button>
        <button
          type="button"
          className={buttonClass}
          disabled={saving}
          onClick={state.kind === 'conflict' ? onReload : onCancel}
        >
          {state.kind === 'conflict' ? 'Discard edits and reload' : 'Cancel'}
        </button>
      </div>
    </form>
  )
}
