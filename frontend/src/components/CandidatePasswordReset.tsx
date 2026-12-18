import { type FormEvent, useRef, useState, useSyncExternalStore } from 'react'
import { isAuthRetryableFetchError, isAuthSessionMissingError, type Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'

const resetPath = '/candidate/reset-password'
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

const formClass = 'max-w-sm space-y-3'
const fieldClass = 'mt-1 w-full rounded-md border px-3 py-2'
const buttonClass = 'rounded-md border px-4 py-2 disabled:opacity-60'

export default function CandidatePasswordReset() {
  const access = useSyncExternalStore(subscribeToRecovery, readRecovery)
  const [requested, setRequested] = useState(false)
  const [complete, setComplete] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const pending = useRef(false)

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

  return (
    <main className="mx-auto max-w-xl space-y-4 px-5 py-10">
      <h1 className="text-2xl font-semibold">Reset your candidate password</h1>

      {complete ? (
        <p role="status">Password updated. You can sign in with your new password.</p>
      ) : access.kind === 'checking' ? (
        <p role="status">Checking your password reset link…</p>
      ) : access.kind === 'verified' ? (
        <form className={formClass} onSubmit={updatePassword}>
          <label className="block">
            New password
            <input className={fieldClass} name="password" type="password" autoComplete="new-password" required disabled={busy} />
          </label>
          <label className="block">
            Confirm new password
            <input className={fieldClass} name="confirmation" type="password" autoComplete="new-password" required disabled={busy} />
          </label>
          <button className={buttonClass} type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save new password'}</button>
        </form>
      ) : requested ? (
        <p role="status">If the address is eligible for recovery, check your inbox for a password reset link.</p>
      ) : (
        <form className={formClass} onSubmit={requestLink}>
          {access.kind === 'expired' && <p role="alert">This reset link is invalid or expired. Request a new link.</p>}
          <label className="block">
            Email address
            <input className={fieldClass} name="email" type="email" autoComplete="email" required disabled={busy} />
          </label>
          <button className={buttonClass} type="submit" disabled={busy}>{busy ? 'Sending…' : 'Send reset link'}</button>
        </form>
      )}

      {message && <p role="alert">{message}</p>}
      {!busy && <a className="underline" href="/candidate">Back to candidate sign-in</a>}
    </main>
  )
}
