import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import type { Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'
import { Button } from './base/buttons/button'
import { Input } from './base/input/input'
import RecruiterVacancyWorkspace from './RecruiterVacancyWorkspace'
import { StaffSignInLinks } from './StaffRoleAccess'
import './staff-auth.css'

type StaffState = 'checking' | 'signed-out' | 'allowed' | 'denied' | 'error'

function validateEmail(value: string, typeMismatch: boolean) {
  if (!value.trim()) return 'Enter your work email address.'
  return typeMismatch ? 'Enter a valid email address.' : ''
}

function validatePassword(value: string) {
  return value ? '' : 'Enter your password.'
}

function StaffShell({ children, split = false }: { children: ReactNode; split?: boolean }) {
  return (
    <div className="staff-auth">
      <header className="staff-auth__header">
        <div className="staff-auth__brand">
          <span className="staff-auth__mark" aria-hidden="true">H</span>
          <div>
            <strong>HireWise</strong>
            <span>Surge Global careers</span>
          </div>
        </div>
      </header>

      <main className={split ? 'staff-auth__layout' : 'staff-auth__workspace'}>
        {children}
        {split && <div className="staff-auth__visual" aria-hidden="true" />}
      </main>
    </div>
  )
}

export default function StaffAccess({ workspace }: { workspace: boolean }) {
  const [session, setSession] = useState<Session | null | undefined>(undefined)
  const [state, setState] = useState<StaffState>('checking')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [emailError, setEmailError] = useState('')
  const [passwordError, setPasswordError] = useState('')
  const emailInput = useRef<HTMLInputElement>(null)
  const passwordInput = useRef<HTMLInputElement>(null)
  const currentUserId = useRef<string | null>(null)

  useEffect(() => {
    const { data } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      const nextUserId = nextSession?.user.id ?? null
      const userChanged = nextUserId !== currentUserId.current

      currentUserId.current = nextUserId
      setSession(nextSession)

      if (nextSession === null) {
        setState('signed-out')
      } else if (userChanged) {
        setState('checking')
      }
    })

    return () => data.subscription.unsubscribe()
  }, [])

  useEffect(() => {
    if (session === undefined) return

    if (session === null) {
      if (workspace) window.location.replace('/staff/sign-in')
      return
    }

    const controller = new AbortController()

    async function verify(accessToken: string) {
      try {
        const response = await fetch('/api/staff/recruiter', {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal: controller.signal,
        })

        if (controller.signal.aborted) return

        if (response.status === 403) {
          setState('denied')
        } else if (response.status === 401) {
          setMessage('Your session could not be verified. Please sign in again.')
          setState('error')
        } else if (!response.ok) {
          setMessage('Staff access is temporarily unavailable.')
          setState('error')
        } else if (workspace) {
          setState('allowed')
        } else {
          window.location.replace('/staff/recruiter')
        }
      } catch {
        if (!controller.signal.aborted) {
          setMessage('Could not reach the staff service.')
          setState('error')
        }
      }
    }

    void verify(session.access_token)
    return () => controller.abort()
  }, [session, workspace, attempt])

  async function signOut() {
    const { error } = await supabase.auth.signOut({ scope: 'local' })
    if (error) {
      setMessage('Sign-out failed. Please try again.')
      return
    }
    window.location.replace('/staff/sign-in')
  }

  if (state === 'checking') {
    return (
      <StaffShell>
        <p className="staff-auth__message staff-auth__message--neutral" role="status">Checking staff access…</p>
      </StaffShell>
    )
  }

  if (state === 'denied' || state === 'error' || state === 'allowed') {
    return (
      <StaffShell>
        <h1>
          {state === 'allowed' ? 'Recruiter workspace'
            : state === 'denied' ? 'Access denied'
            : 'Could not verify staff access'}
        </h1>

        {state === 'allowed' && (
          <p className="staff-auth__intro">Signed in as <strong>{session?.user.email}</strong></p>
        )}
        {workspace && state === 'allowed' && session && (
          <RecruiterVacancyWorkspace
            key={session.user.id}
            accessToken={session.access_token}
          />
        )}
        {state === 'denied' && (
          <p className="staff-auth__message">This account does not have recruiter access.</p>
        )}
        {message && <p className="staff-auth__message" role="status">{message}</p>}

        <div className="staff-auth__actions">
          {state === 'error' && (
            <Button size="lg" className="staff-auth__primary" onPress={() => {
              setState('checking')
              setMessage('')
              setAttempt(value => value + 1)
            }}>
              Try again
            </Button>
          )}

          <Button size="lg" color="secondary" className="staff-auth__secondary" onPress={signOut}>
            Sign out
          </Button>
        </div>
      </StaffShell>
    )
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return

    const values = new FormData(event.currentTarget)
    const email = String(values.get('email') ?? '').trim()
    const password = String(values.get('password') ?? '')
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
      const { error } = await supabase.auth.signInWithPassword({
        email,
        password,
      })

      if (error) {
        setMessage(
          error.code === 'invalid_credentials'
            ? 'Email or password is incorrect.'
            : 'Sign-in failed. Please try again.',
        )
      }
    } catch {
      setMessage('Could not reach the sign-in service.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <StaffShell split>
      <section className="staff-auth__content" aria-labelledby="staff-auth-title">
        <h1 id="staff-auth-title">Staff sign-in</h1>
        <p className="staff-auth__intro">Use the work account provided by your administrator.</p>

        <form className="staff-auth__form" noValidate onSubmit={handleSubmit}>
          <Input
            ref={emailInput}
            name="email"
            type="email"
            label="Work email"
            autoComplete="email"
            size="lg"
            wrapperClassName="staff-auth__field"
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
            name="password"
            type="password"
            label="Password"
            autoComplete="current-password"
            size="lg"
            wrapperClassName="staff-auth__field"
            inputClassName="staff-auth__password"
            isRequired
            validationBehavior="aria"
            isInvalid={Boolean(passwordError)}
            hint={passwordError}
            onChange={value => {
              if (passwordError) setPasswordError(validatePassword(value))
            }}
            hideRequiredIndicator
          />
          <Button type="submit" size="xl" className="staff-auth__primary staff-auth__submit" isDisabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </Button>
        </form>

        {message && <p className="staff-auth__message" role="alert">{message}</p>}
        <StaffSignInLinks />
      </section>
    </StaffShell>
  )
}
