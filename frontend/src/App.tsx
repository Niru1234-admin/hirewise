import CandidateAccess from './components/CandidateAccess'
import './index.css'

export default function App() {
  const pathname = window.location.pathname.replace(/\/$/, '')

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