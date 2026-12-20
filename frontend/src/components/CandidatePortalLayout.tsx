import { useRef, useState, type ReactNode } from 'react'
import { ArrowLeft, ArrowRight } from '@untitledui/icons'
import dashboardLogo from '../assets/hirewise-dashboard-logo.png'
import { candidatePages, candidateThemeKey, readCandidateTheme, type CandidatePage } from './candidateRoutes'
import './candidate-dashboard.css'
import './candidate-pages.css'

type Icon = 'grid' | 'briefcase' | 'file' | 'settings' | 'help' | 'menu' | 'close' | 'sun' | 'moon'
  | 'calendar' | 'right' | 'left' | 'upload' | 'check' | 'chevron'

const navigation = [
  { page: 'dashboard', label: 'Dashboard', icon: 'grid' },
  { page: 'jobs', label: 'Jobs', icon: 'briefcase' },
  { page: 'applications', label: 'My Applications', icon: 'file' },
  { page: 'settings', label: 'Settings', icon: 'settings' },
  { page: 'help', label: 'Help', icon: 'help' },
] as const

export function CandidatePortalIcon({ name }: { name: Icon }) {
  if (name === 'left' || name === 'right') {
    const Arrow = name === 'left' ? ArrowLeft : ArrowRight
    return <Arrow aria-hidden="true" className="candidate-dashboard__line-icon" />
  }
  return <span aria-hidden="true" className={`candidate-dashboard__icon candidate-dashboard__icon--${name}`} />
}

function CandidateBrand() {
  return (
    <div className="candidate-dashboard__brand">
      <img src={dashboardLogo} alt="" width="36" height="36" />
      <div>
        <strong>HireWise</strong>
        <span>Surge Global careers</span>
      </div>
    </div>
  )
}

function CandidateNavigation({ page, onNavigate, onLogout, logoutError }: {
  page: CandidatePage
  onNavigate: () => void
  onLogout: () => void
  logoutError?: string
}) {
  return (
    <aside className="candidate-dashboard__rail" id="candidate-navigation" tabIndex={-1}>
      <CandidateBrand />
      <nav className="candidate-dashboard__nav" aria-label="Candidate dashboard">
        {navigation.map(item => (
          <div key={item.page} className="candidate-dashboard__nav-item">
            {item.page === 'settings' && <hr className="candidate-dashboard__divider" />}
            <a className="candidate-dashboard__nav-link" href={candidatePages[item.page]}
              aria-current={page === item.page ? 'page' : undefined} onClick={onNavigate}>
              <CandidatePortalIcon name={item.icon} />
              {item.label}
            </a>
          </div>
        ))}
      </nav>
      <div className="candidate-dashboard__logout">
        <button type="button" onClick={onLogout}>Log out</button>
        {logoutError && <p className="candidate-dashboard__logout-error" role="alert">{logoutError}</p>}
      </div>
    </aside>
  )
}

export default function CandidatePortalLayout({ page, initials, accountLabel, onLogout, logoutError, children }: {
  page: CandidatePage
  initials?: string
  accountLabel?: string
  onLogout: () => void
  logoutError?: string
  children: ReactNode
}) {
  const [dark, setDark] = useState(() => readCandidateTheme() === 'dark')
  const [menuOpen, setMenuOpen] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)

  function toggleTheme() {
    const nextDark = !dark
    setDark(nextDark)
    try {
      window.localStorage.setItem(candidateThemeKey, nextDark ? 'dark' : 'light')
    } catch {
      // Theme switching remains available for the current page.
    }
  }

  return (
    <div
      className="candidate-dashboard"
      data-theme={dark ? 'dark' : 'light'}
      data-menu-open={menuOpen}
      onKeyDown={event => {
        if (menuOpen && event.key === 'Escape') {
          setMenuOpen(false)
          menuButton.current?.focus()
        }
      }}
    >
      <a className="candidate-dashboard__skip" href={menuOpen ? '#candidate-navigation' : '#candidate-content'}>
        Skip to content
      </a>
      <header className="candidate-dashboard__toolbar">
        <div className="candidate-dashboard__mobile-brand">
          <button
            className="candidate-dashboard__icon-button"
            ref={menuButton}
            type="button"
            aria-label={menuOpen ? 'Close navigation' : 'Open navigation'}
            aria-controls="candidate-navigation"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(open => !open)}
          >
            <CandidatePortalIcon name={menuOpen ? 'close' : 'menu'} />
          </button>
          <CandidateBrand />
        </div>
        <button
          type="button"
          className="candidate-dashboard__icon-button"
          aria-label={dark ? 'Switch to light mode' : 'Switch to dark mode'}
          onClick={toggleTheme}
        >
          <CandidatePortalIcon name={dark ? 'sun' : 'moon'} />
        </button>
        <a className="candidate-dashboard__account" href={candidatePages.settings}
          aria-label="Account settings" title={accountLabel ?? 'Candidate account'} onClick={() => setMenuOpen(false)}>
          <span className="candidate-dashboard__initials" aria-hidden="true">
            {initials}
          </span>
        </a>
      </header>
      {menuOpen && <h1 className="candidate-dashboard__menu-heading">Candidate portal</h1>}
      <CandidateNavigation
        page={page}
        onNavigate={() => setMenuOpen(false)}
        onLogout={onLogout}
        logoutError={logoutError}
      />
      <main className="candidate-dashboard__main" id="candidate-content" tabIndex={-1}>
        {children}
      </main>
    </div>
  )
}
