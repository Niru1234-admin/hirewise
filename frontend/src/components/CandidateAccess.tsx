import { type FormEvent, useEffect, useRef, useState } from 'react'
import { isAuthApiError, type Session } from '@supabase/supabase-js'
import { Button } from '@/components/base/buttons/button'
import { Input } from '@/components/base/input/input'
import { supabase } from '../supabase'
import CandidatePortal from './CandidatePortal'
import { CandidateAuthBrand, CandidateAuthVisual } from './CandidateAuthVisual'
import { readCandidateTheme } from './candidateRoutes'
import './candidate-auth.css'
import './candidate-sign-in.css'
import './candidate-account.css'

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
  const registrationHeading = useRef<HTMLHeadingElement>(null)
  const emailInput = useRef<HTMLInputElement>(null)
  const passwordInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const { data } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession)
      setLoading(false)
    })
    return () => data.subscription.unsubscribe()
  }, [])

  useEffect(() => {
    if (registering) registrationHeading.current?.focus()
  }, [registering])

  if (loading) return <p role="status">Checking your session…</p>

  if (session) {
    return (
      <CandidatePortal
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
    const firstName = String(form.get('first_name') ?? '').trim()
    const lastName = String(form.get('last_name') ?? '').trim()
    setMessage('')

    if (registering && (!firstName || !lastName || firstName.length > 100 || lastName.length > 100)) {
      setMessage('Enter your first and last name using up to 100 characters each.')
      const field = !firstName || firstName.length > 100 ? 'first_name' : 'last_name'
      event.currentTarget.querySelector<HTMLInputElement>(`[name="${field}"]`)?.focus()
      return
    }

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
          options: {
            emailRedirectTo: `${window.location.origin}/candidate`,
            data: { first_name: firstName, last_name: lastName, display_name: `${firstName} ${lastName}` },
          },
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
    <div className={'candidate-auth candidate-sign-in' + (registering ? ' candidate-account candidate-account--register' : '')}
      data-theme={registering ? readCandidateTheme() : undefined}>
      <main className="candidate-auth__layout">
        <section className="candidate-auth__content" aria-labelledby="candidate-auth-title">
          <CandidateAuthBrand />
          <h1 id="candidate-auth-title" ref={registering ? registrationHeading : undefined} tabIndex={registering ? -1 : undefined}>
            {registering ? 'Create an account' : 'Welcome'}
          </h1>
          <p className="candidate-auth__intro">{registering
            ? 'Create your candidate account to submit and track applications.'
            : 'Sign in to your HireWise account.'}</p>

          <form className="candidate-auth__form" noValidate onSubmit={handleSubmit}>
            {registering && (
              <>
                <Input label="First name" name="first_name" autoComplete="given-name" maxLength={100}
                  placeholder="Your first name" size="lg" wrapperClassName="candidate-sign-in__input"
                  validationBehavior="aria" isRequired hideRequiredIndicator />
                <Input label="Last name" name="last_name" autoComplete="family-name" maxLength={100}
                  placeholder="Your last name" size="lg" wrapperClassName="candidate-sign-in__input"
                  validationBehavior="aria" isRequired hideRequiredIndicator />
              </>
            )}
            <Input
              ref={emailInput}
              label="Email address"
              name="email"
              type="email"
              autoComplete="email"
              placeholder="you@example.com"
              size="lg"
              wrapperClassName="candidate-sign-in__input"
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
              placeholder={registering ? 'Choose password' : 'Enter your password'}
              size="lg"
              wrapperClassName="candidate-auth__password candidate-sign-in__input"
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

            {!registering && (
              <a
                className="candidate-sign-in__recovery"
                href="/candidate/reset-password"
              >
                Forgot your password?
              </a>
            )}

            <Button type="submit" size="xl" className="candidate-auth__submit" isDisabled={busy}>
              {busy ? 'Please wait…' : registering ? 'Create account' : 'Sign in'}
            </Button>
          </form>

          {message && <p className="candidate-auth__message" role="status">{message}</p>}

          <div className="candidate-auth__switch">
            <span>{registering ? 'Already have an account?' : 'New to HireWise?'}</span>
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

        <CandidateAuthVisual />
        {!registering && (
          <p className="candidate-sign-in__legal">
            By signing in, you agree to our <span>Terms of Service</span> and <span>Privacy Policy</span>.
          </p>
        )}
      </main>
    </div>
  )
}
