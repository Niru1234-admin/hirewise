import CandidateAccess from './components/CandidateAccess'
import CandidatePasswordReset from './components/CandidatePasswordReset'
import './index.css'
import StaffAccess from './components/StaffAccess'
import StaffRoleAccess from './components/StaffRoleAccess'
import { resolveStaffRoleRoute } from './components/staffRoleRoutes'

export default function App() {
  const pathname = window.location.pathname.replace(/\/$/, '')

  const staffRoleRoute = resolveStaffRoleRoute(pathname)
  if (staffRoleRoute) {
    return (
      <StaffRoleAccess
        key={`${staffRoleRoute.config.role}:${staffRoleRoute.workspace}`}
        {...staffRoleRoute}
      />
    )
  }

  if (pathname === '/staff/sign-in' || pathname === '/staff/recruiter') {
    return <StaffAccess workspace={pathname === '/staff/recruiter'} />
  }

  if (pathname === '/candidate/reset-password') {
    return <CandidatePasswordReset />
  }

  const vacancyRoute = pathname.match(/^\/careers\/vacancies\/([^/]+)$/)
  if (vacancyRoute) {
    return <CandidateAccess vacancyId={vacancyRoute[1]} />
  }

  if (pathname === '' || pathname === '/candidate') {
    return <CandidateAccess />
  }

  return (
    <main>
      <h1>Page not found</h1>
      <a href="/candidate">Go to the candidate portal</a>
    </main>
  )
}
