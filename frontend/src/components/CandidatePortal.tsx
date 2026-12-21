import { useEffect, useState } from 'react'
import type { Session, User } from '@supabase/supabase-js'
import { Button } from '@/components/base/buttons/button'
import { supabase } from '../supabase'
import CandidateDashboardHome from './CandidateDashboardHome'
import CandidateHelp from './CandidateHelp'
import CandidatePortalLayout from './CandidatePortalLayout'
import CandidateSettings from './CandidateSettings'
import type { CandidatePage } from './candidateRoutes'
import MyApplications from './MyApplications'
import VacancyDetail from './VacancyDetail'
import VacancyList from './VacancyList'

type AccountState =
  | { status: 'loading' }
  | { status: 'ready'; email: string }
  | { status: 'error'; message: string }

function getCandidateName(user: User) {
  const metadata: Record<string, unknown> = user.user_metadata
  const hasName = (value: unknown): value is string => typeof value === 'string' && Boolean(value.trim())
  const first = [metadata.first_name, metadata.given_name].find(hasName)
  const last = [metadata.last_name, metadata.family_name].find(hasName)
  const preferred = hasName(metadata.display_name) ? metadata.display_name : undefined
  const full = [preferred, metadata.full_name, metadata.name].find(hasName)
  const name = full?.trim() || [first?.trim(), last?.trim()].filter(Boolean).join(' ')
  const parts = name ? name.split(/\s+/) : []
  const initials = (parts.length > 1 ? [parts[0], parts[parts.length - 1]] : parts)
    .map(part => Array.from(part)[0]).join('').toLocaleUpperCase()
  const applicationName = {
    firstName: first?.trim().slice(0, 100) ?? '',
    lastName: last?.trim().slice(0, 100) ?? '',
  }
  return { name, firstName: preferred ? parts[0] : applicationName.firstName || parts[0], initials, applicationName }
}

function resolvePage(vacancyId?: string): CandidatePage {
  const view = new URLSearchParams(window.location.search).get('view')
  if (vacancyId || view === 'jobs') return 'jobs'
  if (view === 'applications' || view === 'settings' || view === 'help') return view
  return 'dashboard'
}

export default function CandidatePortal({ session, vacancyId }: { session: Session; vacancyId?: string }) {
  const [account, setAccount] = useState<AccountState>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const [logoutError, setLogoutError] = useState('')
  const accessToken = session.access_token
  const page = resolvePage(vacancyId)
  const { name, firstName, initials, applicationName } = getCandidateName(session.user)

  useEffect(() => {
    const controller = new AbortController()

    async function loadAccount() {
      try {
        const response = await fetch('/api/me', {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal: controller.signal,
        })
        if (!response.ok) {
          throw new Error(response.status === 401
            ? 'Your session could not be verified. Please sign out and sign in again.'
            : 'Could not reach the account service. Please try again.')
        }
        const verified: { email: string } = await response.json()
        if (!controller.signal.aborted) setAccount({ status: 'ready', email: verified.email })
      } catch (cause) {
        if (!controller.signal.aborted) {
          setAccount({
            status: 'error',
            message: cause instanceof Error ? cause.message : 'Could not load your account.',
          })
        }
      }
    }

    void loadAccount()
    return () => controller.abort()
  }, [accessToken, attempt])

  async function signOut() {
    setLogoutError('')
    const { error } = await supabase.auth.signOut({ scope: 'local' })
    if (error) setLogoutError(error.message)
  }

  const email = account.status === 'ready' ? account.email : undefined
  const avatar = email ? initials || Array.from(email)[0]?.toLocaleUpperCase() : undefined

  return (
    <CandidatePortalLayout page={page} initials={avatar} accountLabel={email} onLogout={signOut} logoutError={logoutError}>
      {account.status === 'loading' && (
        <p className="candidate-dashboard__state" role="status">Loading your account…</p>
      )}
      {account.status === 'error' && (
        <div className="candidate-dashboard__state">
          <p role="alert">{account.message}</p>
          <Button color="tertiary" className="candidate-dashboard__action" onPress={() => {
            setAccount({ status: 'loading' })
            setAttempt(value => value + 1)
          }}>
            Try again
          </Button>
        </div>
      )}
      {account.status === 'ready' && (
        vacancyId ? (
          <VacancyDetail key={vacancyId} id={vacancyId} accessToken={accessToken} candidateName={applicationName} />
        ) : page === 'dashboard' ? <CandidateDashboardHome firstName={firstName} />
          : page === 'applications' ? <MyApplications accessToken={accessToken} />
          : page === 'settings' ? <CandidateSettings displayName={name} email={account.email} />
          : page === 'help' ? <CandidateHelp />
          : <VacancyList accessToken={accessToken} />
      )}
    </CandidatePortalLayout>
  )
}
