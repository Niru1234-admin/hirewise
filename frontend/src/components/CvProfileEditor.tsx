import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import type { ExtractedCv, ProfileResponse } from './CvProfile'

type DraftItem = { id: number; text: string; page: string }
type DraftCv = Record<keyof ExtractedCv, DraftItem[]>

type SaveState =
  | { kind: 'ready' | 'saving' | 'reloading' }
  | { kind: 'error' | 'conflict'; message: string }

const sections = [
  { key: 'skills', title: 'Skills', itemName: 'skill', limit: 128 },
  { key: 'qualifications', title: 'Qualifications', itemName: 'qualification', limit: 60 },
  { key: 'experience', title: 'Work experience and projects', itemName: 'experience or project item', limit: 100 },
] as const

const inputClass = 'block w-full min-w-0 rounded-md border p-2 focus-visible:outline-2'
const secondaryButton =
  'rounded-md border px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50'

function draftRows(items: ExtractedCv['skills']): DraftItem[] {
  return items.map((item, index) => ({ id: index, text: item.text, page: String(item.page) }))
}

function savedItem(item: DraftItem) {
  return { text: item.text.trim(), page: Number(item.page) }
}

export default function CvProfileEditor({
  path,
  accessToken,
  profile,
  revision,
  reviewRequired,
  onSave,
  onCancel,
  onReload,
}: {
  path: string
  accessToken: string
  profile: ExtractedCv
  revision: string
  reviewRequired: boolean
  onSave: (data: ProfileResponse) => void
  onCancel: () => void
  onReload: (onError: (message: string) => void) => void
}) {
  const [expectedRevision] = useState(revision)
  const [draft, setDraft] = useState<DraftCv>(() => ({
    skills: draftRows(profile.skills),
    qualifications: draftRows(profile.qualifications),
    experience: draftRows(profile.experience),
  }))
  const [state, setState] = useState<SaveState>({ kind: 'ready' })
  const nextId = useRef(Math.max(profile.skills.length, profile.qualifications.length, profile.experience.length))
  const activeSave = useRef<AbortController | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const headingId = useId()
  const saving = state.kind === 'saving'
  const reloading = state.kind === 'reloading'
  const busy = saving || reloading

  useEffect(() => {
    heading.current?.focus()
    return () => activeSave.current?.abort()
  }, [])

  function updateItem(section: keyof DraftCv, id: number, field: 'text' | 'page', value: string) {
    setDraft(current => ({
      ...current,
      [section]: current[section].map(item => item.id === id ? { ...item, [field]: value } : item),
    }))
  }

  function addItem(section: keyof DraftCv, limit: number) {
    const item = { id: nextId.current++, text: '', page: '1' }
    setDraft(current => {
      if (current[section].length >= limit) return current
      return { ...current, [section]: [...current[section], item] }
    })
  }

  function removeItem(section: keyof DraftCv, id: number) {
    setDraft(current => ({
      ...current,
      [section]: current[section].filter(item => item.id !== id),
    }))
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (activeSave.current || reloading || state.kind === 'conflict') return

    const revised = {
      skills: draft.skills.map(savedItem),
      qualifications: draft.qualifications.map(savedItem),
      experience: draft.experience.map(savedItem),
    }
    const items = [...revised.skills, ...revised.qualifications, ...revised.experience]
    if (items.some(item => !item.text || !Number.isInteger(item.page) || item.page < 1 || item.page > 20)) {
      setState({ kind: 'error', message: 'Enter a detail and a whole PDF page number from 1 to 20 for each item.' })
      return
    }

    const controller = new AbortController()
    activeSave.current = controller
    setState({ kind: 'saving' })

    try {
      const response = await fetch(path, {
        method: 'PATCH',
        headers: {
          Authorization: `Bearer ${accessToken}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          expected_revision: expectedRevision,
          profile: revised,
          skills_reviewed: new FormData(event.currentTarget).get('skills_reviewed') === 'on',
        }),
        cache: 'no-store',
        signal: controller.signal,
      })
      const result = await response.json().catch(() => null)
      if (controller.signal.aborted) return

      if (response.status === 409) {
        setState({
          kind: 'conflict',
          message: 'The saved CV profile changed. Copy any edits you want to keep, then load the latest profile.',
        })
        return
      }

      if (!response.ok || !result) {
        const errors: Partial<Record<number, string>> = {
          401: 'Your session expired. Please sign in again.',
          403: 'This account does not have recruiter access.',
          404: 'The application or CV is unavailable.',
          422: typeof result?.detail === 'string' ? result.detail : 'Check the CV details and PDF page numbers.',
        }
        setState({ kind: 'error', message: errors[response.status] ?? 'Could not save CV details. Try again.' })
        return
      }

      onSave(result as ProfileResponse)
    } catch {
      if (!controller.signal.aborted) {
        setState({ kind: 'error', message: 'Could not save CV details. Try again.' })
      }
    } finally {
      activeSave.current = null
    }
  }

  function reload() {
    setState({ kind: 'reloading' })
    onReload(message => setState({ kind: 'conflict', message: `${message} Your draft is still available.` }))
  }

  return (
    <form className="space-y-3" aria-labelledby={headingId} onSubmit={save}>
      <h5 id={headingId} ref={heading} tabIndex={-1} className="font-medium">Edit CV details</h5>
      <p className="text-sm">Use View submitted CV above to check the detail and page number for each item.</p>
      {reviewRequired && (
        <p className="text-sm">Record skills supported by the PDF. Keep uncertain skills and contextual mentions in the profile for review without adding them to Skills.</p>
      )}

      {sections.map(({ key, title, itemName, limit }) => (
        <fieldset key={key} disabled={busy} className="min-w-0 space-y-3 rounded-md border px-3 pb-3">
          <legend className="px-1 font-medium">{title}</legend>
          {draft[key].map((item, index) => (
            <div key={item.id} className="grid items-end gap-2 sm:grid-cols-[minmax(0,1fr)_5rem_auto]">
              <label className="text-sm">
                Detail
                <input
                  type="text"
                  maxLength={240}
                  required
                  className={inputClass}
                  value={item.text}
                  onChange={event => updateItem(key, item.id, 'text', event.target.value)}
                />
              </label>
              <label className="text-sm">
                PDF page
                <input
                  type="number"
                  min={1}
                  max={20}
                  step={1}
                  required
                  className={inputClass}
                  value={item.page}
                  onChange={event => updateItem(key, item.id, 'page', event.target.value)}
                />
              </label>
              <button
                type="button"
                className={secondaryButton}
                aria-label={`Remove ${itemName} ${index + 1}`}
                onClick={() => removeItem(key, item.id)}
              >
                Remove
              </button>
            </div>
          ))}
          <button
            type="button"
            className={secondaryButton}
            disabled={draft[key].length >= limit}
            onClick={() => addItem(key, limit)}
          >
            Add {itemName}
          </button>
        </fieldset>
      ))}

      {reviewRequired && (
        <label className="flex items-start gap-2 text-sm">
          <input name="skills_reviewed" type="checkbox" required disabled={busy} />
          I checked the PDF and confirmed the recorded skills and their page references.
        </label>
      )}
      {(state.kind === 'error' || state.kind === 'conflict') && <p role="alert">{state.message}</p>}
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          className="rounded-md bg-slate-900 px-3 py-2 text-sm font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50"
          disabled={busy || state.kind === 'conflict'}
        >
          {saving ? 'Saving…' : 'Save CV details'}
        </button>
        <button
          type="button"
          className={secondaryButton}
          disabled={busy}
          onClick={state.kind === 'conflict' ? reload : onCancel}
        >
          {reloading ? 'Loading latest…' : state.kind === 'conflict' ? 'Discard draft and load latest' : 'Cancel'}
        </button>
      </div>
    </form>
  )
}
