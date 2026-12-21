import { useState, type ReactNode } from 'react'
import type { User } from '@supabase/supabase-js'
import logo from '../assets/hirewise-h-desktop.png'
import dashboard from '../assets/hirewise-dashboard-grid.svg'
import vacancies from '../assets/hirewise-dashboard-briefcase.svg'
import file from '../assets/hirewise-dashboard-file.svg'
import settings from '../assets/hirewise-dashboard-settings.svg'
import moon from '../assets/hirewise-dashboard-moon.svg'
import sun from '../assets/hirewise-dashboard-sun.svg'
import './staff-portal.css'

const navItems = {
  dashboard: ['Dashboard', dashboard],
  vacancies: ['Vacancies', vacancies],
  applicants: ['Applicants', file],
  accounts: ['Staff accounts', file],
  permissions: ['Roles & permissions', settings],
} as const

export type StaffSection = keyof typeof navItems

export type StaffWorkspaceProps = {
  user: User
  accessToken: string
  onLogout: () => void
  message?: string
}

type LayoutProps = Pick<StaffWorkspaceProps, 'user' | 'onLogout' | 'message'> & {
  sections: readonly StaffSection[]
  section?: StaffSection
  navigate?: (section: StaffSection) => void
  busy?: boolean
  children: ReactNode
}
const themeKey = 'hirewise-staff-theme'

function initialTheme() {
  try {
    return localStorage.getItem(themeKey) === 'dark'
  } catch {
    return false
  }
}

export function StaffHeading({ title, description, action }: {
  title: string
  description?: string
  action?: ReactNode
}) {
  return (
    <header className="staff-page-heading">
      <div>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {action}
    </header>
  )
}

export function StaffTable({ label, compact, children }: { label: string; compact?: boolean; children: ReactNode }) {
  return (
    <div className="staff-table-scroll" role="region" aria-label={label} tabIndex={0}>
      <table className={compact ? 'staff-table staff-table--compact' : 'staff-table'}>{children}</table>
    </div>
  )
}

export function StaffBadge({ value }: { value: string }) {
  const tone = ['active', 'published', 'shortlisted', 'Evidence ready'].includes(value) ? 'positive'
    : ['draft', 'manual review'].includes(value) ? 'warning'
      : value === 'screening' ? 'info' : 'neutral'
  return <span className="staff-badge" data-tone={tone}>{value.replaceAll('_', ' ')}</span>
}

export function StaffBack({ children, onClick, disabled }: {
  children: ReactNode
  onClick: () => void
  disabled?: boolean
}) {
  return <button type="button" className="staff-link staff-back" onClick={onClick} disabled={disabled}>
    <span aria-hidden="true">←</span> {children}
  </button>
}

export default function StaffPortalLayout({
  user, onLogout, message, children, sections, section = 'dashboard', navigate, busy,
}: LayoutProps) {
  const [dark, setDark] = useState(initialTheme)
  const metadataName: unknown = user.user_metadata?.display_name ?? user.user_metadata?.full_name
  const name = typeof metadataName === 'string' ? metadataName.trim() : ''
  const account = name || user.email || 'Staff account'
  const initials = (name ? name.split(/\s+/).slice(0, 2).map(part => Array.from(part)[0]).join('')
    : Array.from(user.email?.split('@')[0] ?? '').slice(0, 2).join('')).toUpperCase() || '•'

  function switchTheme() {
    setDark(!dark)
    try {
      localStorage.setItem(themeKey, dark ? 'light' : 'dark')
    } catch {
      // The theme still applies for this visit.
    }
  }

  return (
    <div className="staff-portal" data-theme={dark ? 'dark' : 'light'} data-section={section}>
      <a className="staff-skip" href="#staff-main">Skip to content</a>
      <aside className="staff-sidebar">
        <div className="staff-brand">
          <span className="staff-brand__logo" style={{ '--staff-mark': `url("${logo}")` } as React.CSSProperties} />
          <div><strong>HireWise</strong><span>Surge Global staff</span></div>
        </div>
        <nav className="staff-navigation" aria-label="Staff workspace">
          {sections.map(item => {
            const [label, icon] = navItems[item]
            return <button key={item} type="button"
              aria-current={section === item ? 'page' : undefined}
              disabled={busy}
              onClick={() => navigate?.(item)}>
              <span className="staff-icon" aria-hidden="true" style={{ maskImage: `url("${icon}")` }} />
              {label}
            </button>
          })}
        </nav>
        <div className="staff-session">
          <button type="button" disabled={busy} onClick={onLogout}>Log out</button>
        </div>
      </aside>
      <div className="staff-workspace">
        <header className="staff-toolbar">
          <button type="button" className="staff-tool" aria-label="Dark mode" aria-pressed={dark} onClick={switchTheme}>
            <span className="staff-icon" aria-hidden="true" style={{ maskImage: `url("${dark ? sun : moon}")` }} />
          </button>
          <div className="staff-avatar" role="img" aria-label={`Signed in as ${account}`} title={account}>{initials}</div>
        </header>
        <main className="staff-content" id="staff-main" tabIndex={-1}>
          {message && <p className="staff-feedback staff-feedback--error" role="alert">{message}</p>}
          {children}
        </main>
      </div>
    </div>
  )
}
