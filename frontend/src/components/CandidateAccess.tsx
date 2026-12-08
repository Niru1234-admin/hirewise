import { type FormEvent, useEffect, useRef, useState } from 'react'
import { ArrowLeft } from '@untitledui/icons'
import { isAuthApiError, type Session } from '@supabase/supabase-js'
import { Button } from '@/components/base/buttons/button'
import { Input } from '@/components/base/input/input'
import { supabase } from '../supabase'
import VacancyDetail from './VacancyDetail'
import VacancyList from './VacancyList'
import MyApplications from './MyApplications'
import './candidate-auth.css'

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

function validateEmail(value: string, typeMismatch: boolean) {
  if (!value.trim()) return 'Enter your email address.'
  return typeMismatch ? 'Enter a valid email address.' : ''
}

function validatePassword(value: string) {
  return value ? '' : 'Enter your password.'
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
  const [emailError, setEmailError] = useState('')
  const [passwordError, setPasswordError] = useState('')
  const emailInput = useRef<HTMLInputElement>(null)
  const passwordInput = useRef<HTMLInputElement>(null)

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

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return

    const form = new FormData(event.currentTarget)
    const email = String(form.get('email') ?? '').trim()
    const password = String(form.get('password') ?? '')
    setMessage('')

    const nextEmailError = validateEmail(email, emailInput.current?.validity.typeMismatch ?? false)
    const nextPasswordError = validatePassword(password)
    setEmailError(nextEmailError)
    setPasswordError(nextPasswordError)

    if (nextEmailError || nextPasswordError) {
      const invalidInput = nextEmailError ? emailInput : passwordInput
      invalidInput.current?.focus()
      return
    }

    setBusy(true)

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
        if (isAuthApiError(error) && (
          error.code === 'invalid_credentials' ||
          (!error.code && error.message === 'Invalid login credentials')
        )) {
          setMessage('Email or password is incorrect.')
          return
        }
        if (error) throw error
      }
    } catch (cause) {
      setMessage(cause instanceof Error ? cause.message : 'Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="candidate-auth">
      <header className="candidate-auth__header">
        <div className="candidate-auth__brand">
          <span className="candidate-auth__mark" aria-hidden="true">H</span>
          <div>
            <strong>HireWise</strong>
            <span>Surge Global careers</span>
          </div>
        </div>

        <a className="candidate-auth__back" href="https://surge.global/">
          <ArrowLeft aria-hidden="true" width={16} height={16} />
          Back to Surge Global
        </a>
      </header>

      <main className="candidate-auth__layout">
        <section className="candidate-auth__content" aria-labelledby="candidate-auth-title">
          <h1 id="candidate-auth-title">
            {registering ? 'Create a candidate account' : 'Sign in to HireWise'}
          </h1>
          {!registering && <p className="candidate-auth__intro">Use the email address you registered with.</p>}

          <form className="candidate-auth__form" noValidate onSubmit={handleSubmit}>
            <Input
              ref={emailInput}
              label="Email address"
              name="email"
              type="email"
              autoComplete="email"
              placeholder="you@example.com"
              size="lg"
              isRequired
              validationBehavior="aria"
              isInvalid={Boolean(emailError)}
              hint={emailError}
              onChange={value => {
                if (emailError) {
                  setEmailError(validateEmail(value, emailInput.current?.validity.typeMismatch ?? false))
                }
              }}
              hideRequiredIndicator
            />

            <Input
              ref={passwordInput}
              label="Password"
              name="password"
              type="password"
              autoComplete={registering ? 'new-password' : 'current-password'}
              placeholder="Enter your password"
              size="lg"
              wrapperClassName="candidate-auth__password"
              inputClassName="candidate-auth__password-input"
              isRequired
              validationBehavior="aria"
              isInvalid={Boolean(passwordError)}
              hint={passwordError}
              onChange={value => {
                if (passwordError) setPasswordError(validatePassword(value))
              }}
              hideRequiredIndicator
            />

            <Button type="submit" size="xl" className="candidate-auth__submit" isDisabled={busy}>
              {busy ? 'Please wait…' : registering ? 'Create account' : 'Sign in'}
            </Button>
          </form>

          {message && <p className="candidate-auth__message" role="status">{message}</p>}

          <div className="candidate-auth__switch">
            <span>{registering ? 'Already registered?' : 'New to HireWise?'}</span>
            <Button
              type="button"
              color="link-color"
              size="lg"
              isDisabled={busy}
              onPress={() => {
                setRegistering(!registering)
                setMessage('')
                setEmailError('')
                setPasswordError('')
              }}
            >
              {registering ? 'Sign in' : 'Create an account'}
            </Button>
          </div>
        </section>

        <div className="candidate-auth__visual" aria-hidden="true">
          {/* Add the Blender animation here. */}
        </div>
      </main>
    </div>
  )
}
