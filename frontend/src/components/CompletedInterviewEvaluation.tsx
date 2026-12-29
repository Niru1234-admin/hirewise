import { useState } from 'react'
import type { EvaluationMaterials, SavedInterviewEvaluation, SubmittedEvaluationReview } from './interviewEvaluationContract'
import type { VisibleFollowUps } from './interviewPreparationApi'
import { useCandidateResource } from './useCandidateResource'

export function ReleasedInterviewMaterials({ materials, followUps }: {
  materials: EvaluationMaterials
  followUps: VisibleFollowUps | null
}) {
  return <section className="staff-form" aria-label="Released interview materials">
    <h4>Released questions and rubric</h4>
    <p>Materials v{materials.version} · Rubric v{materials.rubric_version}</p>
    <ol>{materials.questions.map(question => <li key={question.id}>{question.text}</li>)}</ol>
    {followUps && <div>
      <h5>Released follow-ups</h5>
      <ol>{followUps.questions.map(question => <li key={question.id}>{question.text}</li>)}</ol>
    </div>}
  </section>
}

export function SubmittedInterviewEvaluation({ materials, evaluation }: {
  materials: EvaluationMaterials
  evaluation: SavedInterviewEvaluation
}) {
  return <section className="staff-form staff-divider" aria-label="Submitted evaluation">
    <h4>Evaluation submitted</h4>
    {evaluation.submitted_at && <p>
      <time dateTime={evaluation.submitted_at}>{new Date(evaluation.submitted_at).toLocaleString()}</time>
      {' · '}Assessment confirmed
    </p>}
    {materials.criteria.map(criterion => {
      const entry = evaluation.entries.find(item => item.criterion_id === criterion.id)
      return <div className="staff-form staff-divider" key={criterion.id}>
        <h5>{criterion.label}</h5>
        <p>{criterion.description}</p>
        {entry && <dl>
          <dt>Score</dt>
          <dd>{entry.score} / 5 · {criterion.anchors.find(anchor => anchor.value === entry.score)?.descriptor}</dd>
          <dt>Supporting notes</dt><dd style={{ whiteSpace: 'pre-wrap' }}>{entry.notes}</dd>
        </dl>}
        <details>
          <summary>Score descriptors</summary>
          <ol start={0}>{criterion.anchors.map(anchor => <li key={anchor.value}>{anchor.descriptor}</li>)}</ol>
        </details>
      </div>
    })}
  </section>
}

function Review({ path, token }: { path: string; token: string }) {
  const { state, retry } = useCandidateResource<SubmittedEvaluationReview | null>(path, token)
  if (state.kind === 'loading') return <p role="status">Loading completed evaluation…</p>
  if (state.kind === 'error') return <div className="staff-form">
    <p role="alert">Couldn’t load the completed evaluation.</p>
    <div><button type="button" className="staff-button" onClick={retry}>Try again</button></div>
  </div>
  if (!state.data) return <p>No evaluation has been submitted.</p>
  const { materials, follow_ups, evaluation } = state.data
  return <div className="staff-form">
    <ReleasedInterviewMaterials materials={materials} followUps={follow_ups} />
    <SubmittedInterviewEvaluation materials={materials} evaluation={evaluation} />
  </div>
}

export function RecruiterEvaluationReview({ path, token }: { path: string; token: string }) {
  const [opened, setOpened] = useState(false)
  return <details className="staff-divider" onToggle={event => setOpened(event.currentTarget.open)}>
    <summary>Completed evaluation</summary>
    {opened && <Review key={path + token} path={path} token={token} />}
  </details>
}
