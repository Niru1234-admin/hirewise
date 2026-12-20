import careersImage from '../assets/hirewise-dashboard-careers.png'
import { CandidatePortalIcon } from './CandidatePortalLayout'
import { candidatePages } from './candidateRoutes'

export default function CandidateDashboardHome({ firstName }: { firstName?: string }) {
  return (
    <div className="candidate-dashboard__home">
      <header className="candidate-dashboard__heading">
        <h1>{firstName ? `Welcome back, ${firstName}.` : 'Welcome back.'}</h1>
        <p>Explore careers at Surge Global and manage your applications.</p>
      </header>
      <div className="candidate-dashboard__hero">
        <img src={careersImage} alt="" width="1920" height="640" />
      </div>
      <div className="candidate-dashboard__cards">
        <section className="candidate-dashboard__card">
          <div className="candidate-dashboard__card-icon"><CandidatePortalIcon name="file" /></div>
          <div className="candidate-dashboard__card-description">
            <h2>My applications</h2>
            <p>View the status and recruitment history of your submitted applications.</p>
          </div>
          <a className="candidate-dashboard__card-link candidate-dashboard__card-link--primary" href={candidatePages.applications}>
            Track applications
          </a>
        </section>
        <section className="candidate-dashboard__card">
          <div className="candidate-dashboard__card-icon"><CandidatePortalIcon name="briefcase" /></div>
          <div className="candidate-dashboard__card-description">
            <h2>Explore open roles</h2>
            <p>Find a vacancy that fits your skills and apply with your CV.</p>
          </div>
          <a className="candidate-dashboard__card-link" href={candidatePages.jobs}>Browse jobs</a>
        </section>
      </div>
    </div>
  )
}
