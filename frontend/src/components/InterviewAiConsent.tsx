import { useState } from 'react'
import { preparationRequest, type ConsentChoice, type InterviewConsent } from './interviewPreparationApi'
import { useCandidateResource } from './useCandidateResource'

export default function InterviewAiConsent({ applicationId, token }: { applicationId: string; token: string }) {
  const path = '/api/me/applications/' + encodeURIComponent(applicationId) + '/interview-ai-consent'
  const { state, retry, update } = useCandidateResource<InterviewConsent>(path, token)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const currentChoice = state.kind === 'ready' && state.data.notice_version === state.data.recorded_notice_version
    ? state.data.choice : null

  async function choose(choice: ConsentChoice, consent: InterviewConsent) {
    setBusy(true)
    setError('')
    setSaved(false)
    try {
      const stored = await preparationRequest<InterviewConsent>(path, token, 'PUT', {
        choice, notice_version: consent.notice_version, expected_revision: consent.revision,
      })
      update(() => stored)
      setSaved(true)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Couldn’t save your interview AI preference.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="candidate-page__panel candidate-page__stack" aria-label="Personalized interview preparation">
    <h2>Personalized interview preparation</h2>
    <p>If you allow it, HireWise can use job-related facts about your application with a local AI model to draft interview follow-up questions. Recruiters review the questions. People conduct and assess your interview.</p>
    <p>Your interview can be prepared manually. You can change this choice here at any time. The choice is separate from CV-screening consent.</p>
    {state.kind === 'loading' && <p role="status">Loading your preference…</p>}
    {state.kind === 'error' && <div>
      <p role="alert">Couldn’t load your preference.</p>
      <button className="candidate-page__button" type="button" onClick={retry}>Try again</button>
    </div>}
    {state.kind === 'ready' && <>
      <p>Current choice: {currentChoice === 'accepted' ? 'Allowed'
        : currentChoice === 'declined' ? 'Declined' : 'No choice recorded'}.</p>
      {!state.data.screening_ai_allowed && <p>Your existing CV-screening choice means your preparation will be manual.</p>}
      <div className="candidate-page__actions">
        <button type="button" className="candidate-page__button" disabled={busy || currentChoice === 'accepted'}
          onClick={() => void choose('accepted', state.data)}>Allow interview AI</button>
        <button type="button" className="candidate-page__button" disabled={busy || currentChoice === 'declined'}
          onClick={() => void choose('declined', state.data)}>
          {state.data.choice === 'accepted' ? 'Withdraw interview AI consent' : 'Decline interview AI'}
        </button>
      </div>
    </>}
    {saved && <p role="status">Interview AI preference saved.</p>}
    {error && <div><p role="alert">{error}</p>
      <button type="button" className="candidate-page__button" onClick={() => { setError(''); retry() }}>Reload preference</button>
    </div>}
  </section>
}
