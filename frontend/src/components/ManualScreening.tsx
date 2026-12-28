import { useEffect, useRef, useState, type FormEvent } from 'react'

type Evidence = {
  criterion: string
  finding: 'supported' | 'not_established'
  evidence: string
}
type Review = {
  id: string
  criteria_version: number
  evidence: Evidence[]
  notes: string
  reviewed_at: string
}
type ManualData = {
  approval: { id: string; version: number; criteria: { name: string; weight_bps?: number | null }[] } | null
  can_review: boolean
  reviews: Review[]
}

export default function ManualScreening({ path, accessToken, declined, stage }: {
  path: string
  accessToken: string
  declined: boolean
  stage: string
}) {
  const [data, setData] = useState<ManualData>()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [conflict, setConflict] = useState(false)
  const update = useRef<AbortController>(null)

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const response = await fetch(path, {
          headers: { Authorization: 'Bearer ' + accessToken },
          cache: 'no-store',
          signal: controller.signal,
        })
        if (!response.ok) throw new Error('Review unavailable')
        const result: ManualData = await response.json()
        if (!controller.signal.aborted) {
          setData(result)
          setConflict(false)
        }
      } catch {
        if (!controller.signal.aborted) setError('Could not load manual screening.')
      }
    }
    void load()
    return () => {
      controller.abort()
      update.current?.abort()
    }
  }, [accessToken, attempt, path, stage])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!data?.approval || !data.can_review || update.current) return
    const form = new FormData(event.currentTarget)
    const controller = new AbortController()
    update.current = controller
    setSaving(true)
    setError('')
    setMessage('')
    try {
      const response = await fetch(path, {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + accessToken, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          criteria_version_id: data.approval.id,
          expected_review_id: data.reviews[0]?.id ?? null,
          notes: form.get('notes'),
          evidence: data.approval.criteria.map(({ name }, index) => ({
            criterion: name, finding: form.get('finding-' + index), evidence: form.get('evidence-' + index),
          })),
        }),
        signal: controller.signal,
      })
      if (controller.signal.aborted) return
      if (response.status === 409) {
        setConflict(true)
        setError('The review or approved criteria changed. Copy your entries before reloading.')
        return
      }
      if (!response.ok) {
        setError(response.status === 422 ? 'Enter a finding and evidence for each criterion and add review notes.'
          : 'Could not save the review.')
        return
      }
      const result: ManualData = await response.json()
      if (!controller.signal.aborted) {
        setData(result)
        setMessage('Manual review saved.')
      }
    } catch {
      if (!controller.signal.aborted) setError('Could not confirm the review. Reload to check whether it was saved.')
    } finally {
      update.current = null
      if (!controller.signal.aborted) setSaving(false)
    }
  }

  return <section className="staff-workflow">
    <h2>Manual screening</h2>
    <p>{declined ? 'The candidate declined AI processing.' : 'This application has no recorded AI consent.'}</p>
    <p>Review the submitted CV against the approved vacancy criteria, then record your decision in Application progress.</p>
    {error && <p role="alert">{error}</p>}
    {error && (!data || conflict) && <button type="button" className="staff-button"
      onClick={() => { setError(''); setAttempt(attempt + 1) }}>Reload manual screening</button>}
    {message && <p role="status">{message}</p>}
    {!data && !error && <p role="status">Loading manual screening...</p>}
    {data && !data.approval && <p>Approve the vacancy criteria to record a manual review.</p>}
    {data?.approval && data.can_review && (
      <form className="staff-form" key={data.approval.id + ':' + data.reviews[0]?.id + ':' + attempt} onSubmit={save}>
        <h3>Approved criteria v{data.approval.version}</h3>
        <fieldset disabled={saving} className="staff-form">
          <legend className="sr-only">Criterion findings and review notes</legend>
          {data.approval.criteria.map((criterion, index) => (
            <fieldset className="staff-form staff-divider" key={criterion.name}>
              <legend>{criterion.name}{criterion.weight_bps != null && ' (' + (criterion.weight_bps / 100).toFixed(2) + '%)'}</legend>
              <label>Finding
                <select name={'finding-' + index} defaultValue="" required>
                  <option value="" disabled>Select finding</option>
                  <option value="supported">Supported by evidence</option>
                  <option value="not_established">Evidence insufficient</option>
                </select>
              </label>
              <label>Evidence for {criterion.name}
                <textarea name={'evidence-' + index} rows={2} maxLength={1000} required />
              </label>
            </fieldset>
          ))}
          <label>Review notes<textarea name="notes" rows={3} maxLength={4000} required /></label>
          <div><button type="submit" className="staff-button staff-button--primary" disabled={conflict}>
            {saving ? 'Saving review...' : 'Save manual review'}
          </button></div>
        </fieldset>
      </form>
    )}
    {data && data.reviews.length > 0 && <section className="staff-workflow">
      <h3>Manual review history</h3>
      {data.reviews.map(review => <details key={review.id}>
        <summary>Criteria v{review.criteria_version} ? {new Date(review.reviewed_at).toLocaleString()}</summary>
        <p>{review.notes}</p>
        <ul>{review.evidence.map(item => <li key={item.criterion}>
          <strong>{item.criterion}</strong> ? {item.finding === 'supported' ? 'Supported' : 'Evidence insufficient'}
          <p>{item.evidence}</p>
        </li>)}</ul>
      </details>)}
    </section>}
  </section>
}
