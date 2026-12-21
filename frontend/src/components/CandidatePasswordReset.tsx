import { type FormEvent, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { isAuthRetryableFetchError, isAuthSessionMissingError, type Session } from '@supabase/supabase-js'
import { Button } from '@/components/base/buttons/button'
import { Input } from '@/components/base/input/input'
import { supabase } from '../supabase'
import { CandidateAuthBrand, CandidateAuthVisual } from './CandidateAuthVisual'
import { readCandidateTheme } from './candidateRoutes'
import './candidate-account.css'

const resetPath = '/candidate/reset-password'
const recoveryCopy = {
  request: ['Reset password', 'Enter your email address to request a password recovery link.'],
  requested: ['Check your email', 'If an account exists for this address, a password recovery link will be sent. Check your inbox and spam folder.'],
  checking: ['Checking your recovery link', ''],
  verified: ['Choose a new password', 'Enter and confirm your new password after opening the verified recovery link.'],
  complete: ['Password updated', 'Your password has been changed. Sign in with your new password.'],
  expired: ['Recovery link unavailable', 'This recovery link is invalid, expired or already used. You can request another link.'],
} as const
const initialUrl = new URL(window.location.href)
const hash = new URLSearchParams(initialUrl.hash.slice(1))
const isResetRoute = initialUrl.pathname.replace(/\/$/, '') === resetPath
const hasAuthError = isResetRoute && ['error', 'error_code', 'error_description'].some(
  key => initialUrl.searchParams.has(key) || hash.has(key),
)
const hasRecoveryHash = hash.get('type') === 'recovery'
const callbackToken = hasRecoveryHash ? hash.get('access_token') : null
const hasCode = initialUrl.searchParams.has('code')
const hasRecoveryRedirect = isResetRoute && (hasCode || hasRecoveryHash)

type Recovery =
  | { kind: 'request' | 'checking' | 'expired' }
  | { kind: 'verified'; sessionKey: string }

let recovery: Recovery = { kind: hasAuthError ? 'expired' : hasRecoveryRedirect ? 'checking' : 'request' }
const listeners = new Set<() => void>()

function changeRecovery(next: Recovery) {
  recovery = next
  listeners.forEach(listener => listener())
}

function subscribeToRecovery(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

function readRecovery() {
  return recovery
}

function getSessionKey(session: Session) {
  // Supabase keeps this claim stable when it refreshes a session's access token.
  try {
    const payload = session.access_token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/')
    const claims: { session_id?: unknown } = JSON.parse(window.atob(payload))
    if (typeof claims.session_id === 'string' && claims.session_id) return claims.session_id
  } catch {
    // Fall back to comparing the original token if the session has no usable claim.
  }
  return session.access_token
}

// Register before React mounts so the redirect event is captured during client startup.
if (hasRecoveryRedirect && !hasAuthError) {
  const { data: { subscription } } = supabase.auth.onAuthStateChange((event, session) => {
    if (event === 'PASSWORD_RECOVERY' && session && recovery.kind === 'checking') {
      // The client also broadcasts auth events across tabs. Require this tab's processed callback.
      const handledCallback = callbackToken
        ? session.access_token === callbackToken && window.location.hash === ''
        : hasCode && !new URL(window.location.href).searchParams.has('code')
      if (handledCallback) changeRecovery({ kind: 'verified', sessionKey: getSessionKey(session) })
    } else if (recovery.kind === 'verified' && event !== 'INITIAL_SESSION'
      && (!session || getSessionKey(session) !== recovery.sessionKey)) {
      changeRecovery({ kind: 'expired' })
    }
  })

  function expireUncheckedCallback() {
    if (recovery.kind !== 'checking') return
    changeRecovery({ kind: 'expired' })
    subscription.unsubscribe()
  }

  void supabase.auth.initialize().then(({ error }) => {
    if (error) {
      expireUncheckedCallback()
      return
    }
    // Auth 2.120.0 queues the callback event before initialization resolves.
    // Let that timer run before falling back to the request form.
    window.setTimeout(expireUncheckedCallback, 0)
  }, expireUncheckedCallback)
}

export default function CandidatePasswordReset() {
  const access = useSyncExternalStore(subscribeToRecovery, readRecovery)
  const [requested, setRequested] = useState(false)
  const [complete, setComplete] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const pending = useRef(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const state = complete ? 'complete' : requested ? 'requested' : access.kind
  const previousState = useRef(state)

  useEffect(() => {
    if (previousState.current !== state) heading.current?.focus()
    previousState.current = state
  }, [state])

  async function requestLink(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current) return
    const email = String(new FormData(event.currentTarget).get('email') ?? '').trim()
    if (!email) return

    pending.current = true
    setBusy(true)
    setMessage('')
    try {
      const { error } = await supabase.auth.resetPasswordForEmail(email, {
        redirectTo: new URL(resetPath, window.location.origin).href,
      })
      if (isAuthRetryableFetchError(error) && error.status === 0) throw error
      // Keep the confirmation identical for all addresses, including provider rejections.
      setRequested(true)
    } catch {
      setMessage('Could not reach the password recovery service. Try again.')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  async function updatePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current || access.kind !== 'verified') return
    const values = new FormData(event.currentTarget)
    const password = String(values.get('password') ?? '')
    if (!password || password !== values.get('confirmation')) {
      setMessage('Enter matching passwords.')
      return
    }

    pending.current = true
    setBusy(true)
    setMessage('')
    try {
      const { data, error: sessionError } = await supabase.auth.getSession()
      if (isAuthRetryableFetchError(sessionError)) throw sessionError
      if (sessionError || readRecovery() !== access
        || !data.session || getSessionKey(data.session) !== access.sessionKey) {
        changeRecovery({ kind: 'expired' })
        return
      }

      // Supabase enforces this project's password policy and returns validation errors.
      const { error } = await supabase.auth.updateUser({ password })
      if (isAuthRetryableFetchError(error)) throw error
      if (error) {
        if (isAuthSessionMissingError(error) || error.status === 401
          || error.code === 'session_expired' || error.code === 'bad_jwt') {
          changeRecovery({ kind: 'expired' })
        } else {
          setMessage(error.message)
        }
        return
      }

      setComplete(true)
      if (readRecovery() === access) {
        changeRecovery({ kind: 'request' })
        try {
          // In this client, local sign-out clears the browser session before server revocation.
          await supabase.auth.signOut({ scope: 'local' })
        } catch {
          setMessage('If your dashboard opens, sign out there to use your new password.')
        }
      }
    } catch {
      setMessage('The password service is temporarily unavailable. Try again.')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  const [title, intro] = recoveryCopy[state]
  const request = state === 'request' || state === 'expired'

  return (
    <div className={'candidate-auth candidate-sign-in candidate-account candidate-account--recovery candidate-account--' + state}
      data-theme={readCandidateTheme()}>
      <main className="candidate-auth__layout">
        <section className="candidate-auth__content" aria-labelledby="candidate-auth-title">
          <CandidateAuthBrand />
          <h1 id="candidate-auth-title" ref={heading} tabIndex={-1}>{title}</h1>
          {intro && <p className="candidate-auth__intro" role={state === 'expired' ? 'alert' : undefined}>{intro}</p>}
          {(request || state === 'verified') && (
            <form className="candidate-auth__form" onSubmit={request ? requestLink : updatePassword}>
              {request ? <Input label="Email address" name="email" type="email" autoComplete="email"
                placeholder="you@example.com" wrapperClassName="candidate-sign-in__input" size="lg"
                isRequired isDisabled={busy} hideRequiredIndicator />
                : <>
                  <Input label="New password" name="password" type="password" autoComplete="new-password"
                    placeholder="Enter new password" wrapperClassName="candidate-auth__password candidate-sign-in__input"
                    inputClassName="candidate-auth__password-input" size="lg" isRequired isDisabled={busy} hideRequiredIndicator />
                  <Input label="Confirm password" name="confirmation" type="password" autoComplete="new-password"
                    placeholder="Confirm new password" wrapperClassName="candidate-auth__password candidate-sign-in__input"
                    inputClassName="candidate-auth__password-input" size="lg" isRequired isDisabled={busy} hideRequiredIndicator />
                </>}
              <Button type="submit" size="xl" className="candidate-auth__submit" isDisabled={busy}>
                {state === 'verified' ? (busy ? 'Updating…' : 'Update password')
                  : busy ? 'Sending…' : state === 'expired' ? 'Send new link' : 'Send reset link'}
              </Button>
            </form>
          )}
          {(state === 'requested' || state === 'complete') && (
            <Button href="/candidate" size="xl" className="candidate-auth__submit candidate-account__primary">
              Back to sign in
            </Button>
          )}
          {state === 'checking' && <p role="status">Verifying your recovery link…</p>}
          {message && <p className="candidate-auth__message" role="alert">{message}</p>}
          {state === 'requested'
            ? <button className="candidate-account__secondary" type="button" onClick={() => {
                changeRecovery({ kind: 'request' })
                setRequested(false)
              }}>Request another link</button>
            : state !== 'complete' && <a className="candidate-account__secondary" href="/candidate">Back to sign in</a>}
        </section>
        <CandidateAuthVisual />
      </main>
    </div>
  )
}
