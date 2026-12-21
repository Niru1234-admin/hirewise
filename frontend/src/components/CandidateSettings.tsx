import { useState, type FormEvent } from 'react'
import { supabase } from '../supabase'
import { CandidatePageHeading } from './CandidatePageParts'

export default function CandidateSettings({ displayName, email }: { displayName: string; email: string }) {
  const [name, setName] = useState(displayName)
  const [saved, setSaved] = useState(displayName)
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState<{ kind: 'error' | 'success'; text: string }>()

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = name.trim()
    if (busy || !value || value === saved) return
    setBusy(true)
    setFeedback(undefined)
    try {
      const { error } = await supabase.auth.updateUser({ data: { display_name: value } })
      if (error) throw error
      setName(value)
      setSaved(value)
      setFeedback({ kind: 'success', text: 'Changes saved.' })
    } catch {
      setFeedback({ kind: 'error', text: 'Couldn’t save your display name. Please try again.' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="candidate-page">
      <CandidatePageHeading title="Settings" />
      <form className="candidate-page__stack candidate-page__narrow" onSubmit={save}>
        <section className="candidate-page__panel candidate-page__stack">
          <h2>Profile</h2>
          <label>Display name<input className="candidate-page__field" name="displayName" autoComplete="name" maxLength={100}
            required disabled={busy} value={name} onChange={event => {
              setName(event.target.value)
              setFeedback(undefined)
            }} /></label>
          <label>Email address<input className="candidate-page__field" type="email" value={email}
            readOnly aria-describedby="candidate-email-note" /></label>
          <p id="candidate-email-note">Email changes aren’t available in the candidate portal.</p>
        </section>
        <div className="candidate-page__actions">
          <button type="submit" className="candidate-page__button candidate-page__button--primary"
            disabled={busy || !name.trim() || name.trim() === saved}>{busy ? 'Saving…' : 'Save changes'}</button>
        </div>
        {feedback && <p role={feedback.kind === 'error' ? 'alert' : 'status'}>{feedback.text}</p>}
      </form>
    </div>
  )
}
