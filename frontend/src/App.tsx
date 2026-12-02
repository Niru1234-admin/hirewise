import VacancyDetail from './components/VacancyDetail'
import VacancyList from './components/VacancyList'
import CandidateAccess from './components/CandidateAccess'
import './index.css'


function HomeHero() {
  return (
    <header className="hero">
      {/* Place your exported Blender video inside this layer later. */}
      <div className="hero-art" aria-hidden="true" />

      <nav className="navbar" aria-label="Main navigation">
        <a className="wordmark" href="/">HIREWISE</a>

        <div className="nav-links">
          <a href="https://surge.global/careers/">About Surge</a>
          <a href="#openings">Open roles</a>
          <a href="#process">How hiring works</a>
        </div>
      </nav>

      <div className="hero-copy">
        <p>Careers at Surge Global</p>
        <h1>Find your place<br />at Surge.</h1>
        <p>Explore roles in engineering, design and data.</p>
        <a className="hero-button" href="#openings">Browse open roles ↓</a>
      </div>
    </header>
  )
}

function HiringProcess(){
  return (
    <section id="process" className="process" aria-labelledby="process-title">
      <h2 id="process-title">How hiring works</h2>
      <p>AI helps surface CV evidence. People make every hiring decision.</p>

      <ol className="steps">
        <li><strong>Apply</strong><p>Submit your CV and a few details.</p></li>
        <li><strong>Human review</strong><p>A recruiter will reviews your application.</p></li>
        <li><strong>Interview</strong><p>Meet the team and discuss your work.</p></li>
        <li><strong>Outcome</strong><p>Submit your CV and a few details.</p></li>
      </ol>
    </section>
  )
}

export default function App() {
  const pathname = window.location.pathname

  if (pathname.replace(/\/$/, '') === '/candidate') {
    return <CandidateAccess />
  }

  const vacancyRoute = pathname.match(
    /^\/careers\/vacancies\/(?<id>[^/]+)\/?$/,
  )

  if (vacancyRoute) {
    return <VacancyDetail key={vacancyRoute[1]} id={vacancyRoute[1]} />
  }

  return (
    <>
      <HomeHero />
      <main>
        <VacancyList />
        <HiringProcess />
      </main>
      <footer>Hirewise - Careers at Surge Global2026</footer>
    </>
  )
}
