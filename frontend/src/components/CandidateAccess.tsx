import { useEffect, useState } from 'react'
import type { Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'
import VacancyDetail from './VacancyDetail'
import VacancyList from './VacancyList'
import MyApplications from './MyApplications'

function CandidateDashboard({
  session,
  vacancyId,
}: {
  session: Session
  vacancyId?: string
}) {
  const [email, setEmail] = useState('')
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const accessToken = session.access_token

  useEffect(() => {
    const controller = new AbortController()

    async function loadAccount() {
      try {
        const response = await fetch('/api/me', {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal: controller.signal,
        })

        if (!response.ok) {
          throw new Error(
            response.status === 401
              ? 'Your session could not be verified. Please sign out and sign in again.'
              : 'Could not reach the account service. Check that FastAPI is running.',
          )
        }

        const account = await response.json()
        if (!controller.signal.aborted) {
          setEmail(account.email)
          setError('')
        }
      } catch (cause) {
        if (!controller.signal.aborted) {
          setEmail('')
          setError(
            cause instanceof Error ? cause.message : 'Could not load your account.',
          )
        }
      }
    }

    void loadAccount()
    return () => controller.abort()
  }, [accessToken, attempt])

  async function signOut() {
    const { error } = await supabase.auth.signOut({ scope: 'local' })
    if (error) setError(error.message)
  }

  return (
    <>
      <header>
        <h1>Candidate dashboard</h1>

        {error ? (
          <>
            <p role="alert">{error}</p>
            <button type="button" onClick={() => setAttempt(value => value + 1)}>
              Try again
            </button>
          </>
        ) : email ? (
          <p>Signed in as {email}</p>
        ) : (
          <p role="status">Loading your account…</p>
        )}

        <button type="button" onClick={signOut}>Sign out</button>
      </header>

      {email && !error && (
        vacancyId ? (
          <VacancyDetail
            key={vacancyId}
            id={vacancyId}
            accessToken={accessToken}
          />
        ) : (
          <main>
            <VacancyList accessToken={accessToken} />
            <MyApplications accessToken={session.access_token} />
          </main>
        )
      )}
    </>
  )
}

export default function CandidateAccess({
  vacancyId,
}: {
  vacancyId?: string
}) {
  const [session, setSession] = useState<Session | null>(null)
  const [loading, setLoading] = useState(true)
  const [registering, setRegistering] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    const { data } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession)
      setLoading(false)
    })
    return () => data.subscription.unsubscribe()
  }, [])

  if (loading) return <p role="status">Checking your session…</p>

  if (session) {
    return (
      <CandidateDashboard
        key={session.user.id}
        session={session}
        vacancyId={vacancyId}
      />
    )
  }

  return (
    <main>
      <h1>{registering ? 'Create a candidate account' : 'Candidate sign-in'}</h1>

      <form
        onSubmit={async event => {
          event.preventDefault()
          if (busy) return

          const form = new FormData(event.currentTarget)
          const email = String(form.get('email') ?? '').trim()
          const password = String(form.get('password') ?? '')
          setBusy(true)
          setMessage('')

          try {
            if (registering) {
              const { data, error } = await supabase.auth.signUp({
                email,
                password,
                options: { emailRedirectTo: `${window.location.origin}/candidate` },
              })
              if (error) throw error

              if (!data.session) {
                setRegistering(false)
                setMessage('Check your email for a confirmation link, then sign in.')
              }
            } else {
              const { error } = await supabase.auth.signInWithPassword({ email, password })
              if (error) throw error
            }
          } catch (cause) {
            setMessage(cause instanceof Error ? cause.message : 'Please try again.')
          } finally {
            setBusy(false)
          }
        }}
      >
        <p>
          <label>
            Email
            <input name="email" type="email" autoComplete="email" required />
          </label>
        </p>

        <p>
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete={registering ? 'new-password' : 'current-password'}
              required
            />
          </label>
        </p>

        <button type="submit" disabled={busy}>
          {busy ? 'Please wait…' : registering ? 'Create account' : 'Sign in'}
        </button>
      </form>

      {message && <p role="status">{message}</p>}

      <p>
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            setRegistering(!registering)
            setMessage('')
          }}
        >
          {registering ? 'Already registered? Sign in' : 'Create a candidate account'}
        </button>
      </p>
    </main>
  )
}