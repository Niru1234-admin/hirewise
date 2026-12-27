import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import type { Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'
import { Button } from './base/buttons/button'
import { Input } from './base/input/input'
import { CandidateAuthBrand, CandidateAuthVisual } from './CandidateAuthVisual'
import RecruiterVacancyWorkspace from './RecruiterVacancyWorkspace'
import StaffPortalLayout, { StaffHeading } from './StaffPortalLayout'
import { InterviewerSchedule } from './InterviewDetails'
import StaffAccountManagement from './StaffAccountManagement'
import type { StaffRoleRoute } from './staffRoleRoutes'
import './staff-auth.css'

type Props = {
  config: StaffRoleRoute
  workspace: boolean
}

type AuthSession = { session: Session }

type RoleCheck =
  | { kind: 'allowed' }
  | { kind: 'denied' }
  | { kind: 'error'; message: string }

type Verification = { auth: AuthSession; attempt: number; result: RoleCheck }

function StaffShell({ children, title, description }: {
  children: ReactNode
  title: string
  description?: string
}) {
  return (
    <div className="candidate-auth candidate-sign-in staff-sign-in">
      <main className="candidate-auth__layout">
        <section className="candidate-auth__content" aria-labelledby="staff-auth-title">
          <CandidateAuthBrand />
          <h1 id="staff-auth-title">{title}</h1>
          {description && <p className="candidate-auth__intro">{description}</p>}
          {children}
        </section>
        <CandidateAuthVisual />
        <p className="candidate-sign-in__legal">
          By signing in, you agree to our <span>Terms of Service</span> and <span>Privacy Policy</span>.
        </p>
      </main>
    </div>
  )
}

function emailError(value: string, typeMismatch: boolean) {
  if (!value.trim()) return 'Enter your work email address.'
  return typeMismatch ? 'Enter a valid email address.' : ''
}

async function checkStaffRole(role: StaffRoleRoute['role'], token: string, signal: AbortSignal): Promise<RoleCheck> {
  try {
    const path = role === 'recruiter' ? '/api/staff/recruiter' : `/api/staff/access/${role}`
    const response = await fetch(path, {
      headers: { Authorization: `Bearer ${token}` },
      signal,
      cache: 'no-store',
    })
    if (response.status === 403) return { kind: 'denied' }
    if (response.status === 401) {
      return { kind: 'error', message: 'Your session could not be verified. Please sign in again.' }
    }
    if (response.status === 200) {
      const body: unknown = await response.json()
      if (typeof body === 'object' && body !== null && 'role' in body && typeof body.role === 'string') {
        return { kind: body.role === role ? 'allowed' : 'denied' }
      }
    }
  } catch {
    // The caller discards aborted checks along with all other obsolete results.
  }
  return { kind: 'error', message: 'Could not verify staff access. Please try again.' }
}

export default function StaffRoleAccess({ config, workspace }: Props) {
  // undefined = Supabase has not delivered its initial session yet.
  const [auth, setAuth] = useState<AuthSession | null | undefined>(undefined)
  const currentAuth = useRef<AuthSession | null | undefined>(undefined)
  const [verification, setVerification] = useState<Verification | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [showHelp, setShowHelp] = useState(false)
  const [signingOut, setSigningOut] = useState(false)
  const [message, setMessage] = useState('')
  const [emailHint, setEmailHint] = useState('')
  const [passwordHint, setPasswordHint] = useState('')
  const emailInput = useRef<HTMLInputElement>(null)
  const passwordInput = useRef<HTMLInputElement>(null)
  const pending = useRef(false)

  useEffect(() => {
    let subscribed = true
    const { data } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      const previous = currentAuth.current
      if (!subscribed || (previous === null && nextSession === null)) return
      if (previous && nextSession && previous.session.user.id === nextSession.user.id &&
        previous.session.access_token === nextSession.access_token) {
        return
      }

      // Invalidate pending results immediately, before React runs effect cleanup.
      const next = nextSession ? { session: nextSession } : null
      currentAuth.current = next
      setAuth(next)
    })
    return () => {
      subscribed = false
      data.subscription.unsubscribe()
    }
  }, [])

  useEffect(() => {
    if (!auth || signingOut) return

    const controller = new AbortController()
    void checkStaffRole(config.role, auth.session.access_token, controller.signal).then(result => {
      if (!controller.signal.aborted && currentAuth.current === auth) {
        setVerification({ auth, attempt, result })
      }
    })
    return () => controller.abort()
  }, [auth, config.role, attempt, signingOut])

  const result = verification && verification.auth === auth && verification.attempt === attempt
    ? verification.result
    : null

  useEffect(() => {
    if (signingOut || currentAuth.current !== auth) return
    if (workspace && auth === null) window.location.replace(config.signInPath)
    if (!workspace && result?.kind === 'allowed') window.location.replace(config.workspacePath)
  }, [auth, config, result, signingOut, workspace])

  async function signOut() {
    if (pending.current) return
    pending.current = true
    setSigningOut(true)
    setVerification(null)
    setMessage('')
    try {
      const { error } = await supabase.auth.signOut({ scope: 'local' })
      if (error) {
        setMessage('Sign-out failed. Please try again.')
        return
      }
      if (currentAuth.current === auth) {
        currentAuth.current = null
        setAuth(null)
      }
    } catch {
      setMessage('Sign-out failed. Please try again.')
    } finally {
      pending.current = false
      setSigningOut(false)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current) return

    const data = new FormData(event.currentTarget)
    const email = String(data.get('email') ?? '').trim()
    const password = String(data.get('password') ?? '')
    const invalidEmail = emailError(email, emailInput.current?.validity.typeMismatch ?? false)
    const invalidPassword = password ? '' : 'Enter your password.'
    setEmailHint(invalidEmail)
    setPasswordHint(invalidPassword)
    setMessage('')

    if (invalidEmail || invalidPassword) {
      (invalidEmail ? emailInput : passwordInput).current?.focus()
      return
    }

    pending.current = true
    setBusy(true)

    try {
      const { error } = await supabase.auth.signInWithPassword({ email, password })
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
      pending.current = false
      setBusy(false)
    }
  }

  const description = `Sign in to your ${config.role === 'recruiter' ? 'recruiter / HR' : config.title.toLowerCase()} account.`

  // Keep in-progress recruiter edits mounted while a refreshed token is checked for the same account.
  const verifiedRecruiter = workspace && config.role === 'recruiter' && !signingOut && auth &&
    verification?.result.kind === 'allowed' && verification.auth.session.user.id === auth.session.user.id
    ? verification.auth.session
    : null
  if (verifiedRecruiter) {
    const rechecking = result === null
    return (
      <>
        <div hidden={rechecking}>
          <RecruiterVacancyWorkspace key={verifiedRecruiter.user.id} user={verifiedRecruiter.user}
            accessToken={verifiedRecruiter.access_token} onLogout={signOut} message={message} />
        </div>
        {rechecking && (
          <StaffShell title="Welcome" description={description}>
            <p className="candidate-auth__intro" role="status">Checking staff access…</p>
          </StaffShell>
        )}
      </>
    )
  }

  if (auth === undefined || signingOut || (auth && !result) || (workspace && !auth)
    || (!workspace && result?.kind === 'allowed')) {
    return (
      <StaffShell title="Welcome" description={description}>
        <p className="candidate-auth__intro" role="status">
          {signingOut ? 'Signing out…' : result?.kind === 'allowed' ? 'Opening your workspace…' : 'Checking staff access…'}
        </p>
      </StaffShell>
    )
  }

  if (auth && result) {
    if (result.kind === 'allowed' && workspace) {
      const props = {
        user: auth.session.user,
        accessToken: auth.session.access_token,
        onLogout: signOut,
        message,
      }
      if (config.role === 'admin') return <StaffAccountManagement key={props.user.id} {...props} />

      if (config.role === 'interviewer') return <StaffPortalLayout {...props} sections={['dashboard']}>
        <InterviewerSchedule key={props.user.id} accessToken={props.accessToken} />
      </StaffPortalLayout>

      const title = config.role === 'hiring_manager' ? 'Hiring Manager' : config.title
      return (
        <StaffPortalLayout {...props} sections={['dashboard']}>
          <StaffHeading title={`${title} Dashboard`} description="Your staff account is signed in." />
          <section className="staff-panel staff-access-panel">
            <h2>Account access</h2>
            <p>Signed in as {config.title}. No recruitment tasks are available for this role in the current release.</p>
          </section>
        </StaffPortalLayout>
      )
    }

    return (
      <StaffShell title="Welcome" description={description}>
        <div className="candidate-auth__form staff-sign-in__actions">
          <p className="staff-sign-in__message" role="alert">
            {result.kind === 'denied'
              ? 'This account cannot access the selected staff workspace. Sign in with an authorised account.'
              : result.kind === 'error' ? result.message : 'Opening your workspace…'}
          </p>
          {message && <p className="staff-sign-in__message" role="alert">{message}</p>}
          {result.kind === 'error' && (
            <Button size="xl" className="candidate-auth__submit" onPress={() => {
              setMessage('')
              setAttempt(value => value + 1)
            }}>Try again</Button>
          )}
          <Button size="xl" className="candidate-auth__submit" onPress={signOut} isDisabled={busy}>
            Use another account
          </Button>
        </div>
      </StaffShell>
    )
  }

  return (
    <StaffShell title="Welcome" description={description}>
      <form className="candidate-auth__form" noValidate onSubmit={handleSubmit}>
        <Input
          ref={emailInput}
          name="email"
          type="email"
          label="Email address"
          autoComplete="email"
          placeholder="name@company.com"
          size="lg"
          wrapperClassName="candidate-sign-in__input"
          isRequired
          validationBehavior="aria"
          isInvalid={Boolean(emailHint)}
          hint={emailHint}
          onChange={value => {
            if (emailHint) setEmailHint(emailError(value, emailInput.current?.validity.typeMismatch ?? false))
          }}
          hideRequiredIndicator
        />
        <Input
          ref={passwordInput}
          name="password"
          type="password"
          label="Password"
          autoComplete="current-password"
          placeholder="Enter your password"
          size="lg"
          wrapperClassName="candidate-auth__password candidate-sign-in__input"
          inputClassName="candidate-auth__password-input"
          isRequired
          validationBehavior="aria"
          isInvalid={Boolean(passwordHint)}
          hint={passwordHint}
          onChange={value => {
            if (passwordHint) setPasswordHint(value ? '' : 'Enter your password.')
          }}
          hideRequiredIndicator
        />
        <button type="button" className="candidate-sign-in__recovery staff-sign-in__help"
          aria-expanded={showHelp} aria-controls="staff-password-help" onClick={() => setShowHelp(!showHelp)}>
          Forgot your password?
        </button>
        <p id="staff-password-help" className="staff-sign-in__message" hidden={!showHelp}>
          Contact your administrator for help with your staff password.
        </p>
        {message && <p className="staff-sign-in__message" role="alert">{message}</p>}
        <Button type="submit" size="xl" className="candidate-auth__submit" isDisabled={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
    </StaffShell>
  )
}
