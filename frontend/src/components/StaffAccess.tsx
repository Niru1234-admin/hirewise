import { useEffect, useState } from 'react'
import type { Session } from '@supabase/supabase-js'
import { supabase } from '../supabase'
import { Button } from './base/buttons/button'
import { Input } from './base/input/input'

type StaffState = 'checking' | 'signed-out' | 'allowed' | 'denied' | 'error'

export default function StaffAccess({ workspace }: { workspace: boolean }) {
  const [session, setSession] = useState<Session | null | undefined>(undefined)
  const [state, setState] = useState<StaffState>('checking')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const { data } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession)
      setState(nextSession ? 'checking' : 'signed-out')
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
    return <main><p role="status">Checking staff access…</p></main>
  }

  if (state === 'denied' || state === 'error' || state === 'allowed') {
    return (
      <main>
        <h1>
          {state === 'allowed' ? 'Recruiter workspace'
            : state === 'denied' ? 'Access denied'
            : 'Could not verify staff access'}
        </h1>

        {state === 'allowed' && <p>Signed in as {session?.user.email}</p>}
        {state === 'denied' && <p>This account does not have recruiter access.</p>}
        {message && <p role="status">{message}</p>}

        {state === 'error' && (
          <Button onPress={() => {
            setState('checking')
            setMessage('')
            setAttempt(value => value + 1)
          }}>
            Try again
          </Button>
        )}

        <Button onPress={signOut}>Sign out</Button>
      </main>
    )
  }

  return (
    <main>
      <h1>Staff sign-in</h1>
      <p>Use the work account provided by your administrator.</p>

      <form onSubmit={async event => {
        event.preventDefault()
        if (busy) return

        const values = new FormData(event.currentTarget)
        const email = String(values.get('email') ?? '').trim()
        const password = String(values.get('password') ?? '')

        setBusy(true)
        setMessage('')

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
      }}>
        <Input
          name="email"
          type="email"
          label="Work email"
          autoComplete="email"
          isRequired
        />
        <Input
          name="password"
          type="password"
          label="Password"
          autoComplete="current-password"
          isRequired
        />
        <Button type="submit" isDisabled={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>

      {message && <p role="alert">{message}</p>}
    </main>
  )
}