import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import type { Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'
import { Button } from './base/buttons/button'
import { Input } from './base/input/input'
import { staffRoleRoutes, type StaffRoleRoute } from './staffRoleRoutes'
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

export function StaffSignInLinks({ currentRole }: { currentRole?: StaffRoleRoute['role'] }) {
  return (
    <nav className="staff-auth__intro" aria-label="Other staff sign-in pages">
      <ul className="flex flex-wrap gap-x-4 gap-y-2">
        {currentRole && (
          <li><a className="underline underline-offset-2" href="/staff/sign-in">Recruiter sign-in</a></li>
        )}
        {staffRoleRoutes.filter(route => route.role !== currentRole).map(route => (
          <li key={route.role}>
            <a className="underline underline-offset-2" href={route.signInPath}>{route.title} sign-in</a>
          </li>
        ))}
      </ul>
    </nav>
  )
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

function emailError(value: string, typeMismatch: boolean) {
  if (!value.trim()) return 'Enter your work email address.'
  return typeMismatch ? 'Enter a valid email address.' : ''
}

async function checkStaffRole(role: StaffRoleRoute['role'], token: string, signal: AbortSignal): Promise<RoleCheck> {
  try {
    const response = await fetch(`/api/staff/access/${role}`, {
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

  if (auth === undefined || signingOut || (auth && !result) || (workspace && !auth)) {
    return (
      <StaffShell>
        <p className="staff-auth__message staff-auth__message--neutral" role="status">
          {signingOut ? 'Signing out…' : 'Checking staff access…'}
        </p>
      </StaffShell>
    )
  }

  if (auth && result) {
    if (result.kind === 'allowed' && !workspace) {
      return (
        <StaffShell>
          <p className="staff-auth__message staff-auth__message--neutral" role="status">Opening your workspace…</p>
        </StaffShell>
      )
    }

    return (
      <StaffShell>
        <h1>
          {result.kind === 'denied' ? 'Access denied' :
            result.kind === 'error' ? 'Could not verify staff access' :
              `${config.title} workspace`}
        </h1>
        {result.kind === 'allowed' && (
          <p className="staff-auth__intro">Signed in as <strong>{auth.session.user.email}</strong></p>
        )}
        {result.kind === 'denied' && (
          <p className="staff-auth__message" role="alert">
            This account does not have {config.title.toLowerCase()} access.
          </p>
        )}
        {result.kind === 'error' && (
          <p className="staff-auth__message" role="alert">{result.message}</p>
        )}
        {message && <p className="staff-auth__message" role="alert">{message}</p>}
        <div className="staff-auth__actions">
          {result.kind === 'error' && (
            <Button size="lg" className="staff-auth__primary" onPress={() => {
              setMessage('')
              setAttempt(value => value + 1)
            }}>Try again</Button>
          )}
          <Button size="lg" color="secondary" className="staff-auth__secondary"
            onPress={signOut} isDisabled={busy}>
            Sign out
          </Button>
        </div>
        {result.kind !== 'allowed' && <StaffSignInLinks currentRole={config.role} />}
      </StaffShell>
    )
  }

  return (
    <StaffShell split>
      <section className="staff-auth__content" aria-labelledby="staff-role-title">
        <h1 id="staff-role-title">{config.title} sign-in</h1>
        <p className="staff-auth__intro">Use the work account provided by your administrator.</p>
        <form noValidate className="staff-auth__form" onSubmit={handleSubmit}>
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
            size="lg"
            wrapperClassName="staff-auth__field"
            inputClassName="staff-auth__password"
            isRequired
            validationBehavior="aria"
            isInvalid={Boolean(passwordHint)}
            hint={passwordHint}
            onChange={value => {
              if (passwordHint) setPasswordHint(value ? '' : 'Enter your password.')
            }}
            hideRequiredIndicator
          />
          <Button type="submit" size="xl" className="staff-auth__primary staff-auth__submit" isDisabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </Button>
        </form>
        {message && <p className="staff-auth__message" role="alert">{message}</p>}
        <StaffSignInLinks currentRole={config.role} />
      </section>
    </StaffShell>
  )
}
