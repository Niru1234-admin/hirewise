import { CandidatePageHeading } from './CandidatePageParts'
import { CandidatePortalIcon } from './CandidatePortalLayout'
import { aiTransparencyContent } from './aiTransparencyContent'
import { candidatePages } from './candidateRoutes'

export default function CandidateHelp() {
  return (
    <div className="candidate-page">
      <CandidatePageHeading title="Help" />
      <section className="candidate-page__panel candidate-page__faq candidate-page__narrow">
        <h2>Frequently asked questions</h2>
        <details open name="candidate-help">
          <summary>Where can I check my application status?<CandidatePortalIcon name="chevron" /></summary>
          <div><p>Open <a href={candidatePages.applications}>My Applications</a> to see the latest status and next step for each role you’ve applied for.</p></div>
        </details>
        <details name="candidate-help">
          <summary>How is AI used in hiring?<CandidatePortalIcon name="chevron" /></summary>
          <div>
            <p>{aiTransparencyContent.screening}</p>
            <p>{aiTransparencyContent.decisions}</p>
            <p>{aiTransparencyContent.retention}</p>
          </div>
        </details>
      </section>
      <section className="candidate-page__stack">
        <h2>Need more help?</h2>
        <p>A recruitment contact is not available in the portal yet.</p>
      </section>
    </div>
  )
}
