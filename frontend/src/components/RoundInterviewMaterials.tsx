import { useEffect, useState, type FormEvent } from 'react'
import { InterviewQuestions } from './InterviewQuestionFields'
import {
  newQuestion, preparationRequest, type ApprovedMaterials, type Content, type Criterion,
  type MaterialsCopySource, type MaterialsWorkspace, type Scale, type VersionSummary,
} from './interviewPreparationApi'
import { useCandidateResource } from './useCandidateResource'
import { useSharedDraftGeneration } from './useSharedDraftGeneration'

function newCriterion(scale: Scale): Criterion {
  return {
    id: crypto.randomUUID(), label: '', description: '',
    anchors: scale.options.map(option => ({ value: option.value, descriptor: '' })),
  }
}

const materialStatus = {
  not_started: 'No draft yet', draft: 'Draft awaiting approval',
  needs_approval: 'Changes need approval', approved: 'Approved',
}

export function ApprovedMaterialsSummary({ version }: { version: ApprovedMaterials }) {
  return <div className="staff-form">
    <p>Materials v{version.version} · Rubric v{version.rubric_version}</p>
    {version.compatibility_reason === 'criteria_changed' &&
      <p>This rubric is incompatible with the preceding rubric for score comparison.</p>}
    <ol>{version.questions.map(question => <li key={question.id}>{question.text}</li>)}</ol>
    {version.criteria.map(criterion => <details key={criterion.id}>
      <summary>{criterion.label}</summary>
      <p>{criterion.description}</p>
      <ul>{criterion.anchors.map(anchor => <li key={anchor.value}>{anchor.value} · {anchor.descriptor}</li>)}</ul>
    </details>)}
  </div>
}

function ReadyMaterials({ initial, path, token, reload, onSaved }: {
  initial: MaterialsWorkspace
  path: string
  token: string
  reload: () => void
  onSaved?: () => void
}) {
  const [workspace, setWorkspace] = useState(initial)
  const [working, setWorking] = useState<Content | null>(initial.draft)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [history, setHistory] = useState<VersionSummary[] | null>(null)
  const [openedVersion, setOpenedVersion] = useState<ApprovedMaterials | null>(null)
  const [copySources, setCopySources] = useState<MaterialsCopySource[] | null>(null)
  const [copySource, setCopySource] = useState('')
  const generation = useSharedDraftGeneration(path, token)
  const expectedRevision = workspace.draft?.revision ?? 0
  const dirty = working !== workspace.draft

  useEffect(() => {
    if (!dirty) return
    function warn(event: BeforeUnloadEvent) { event.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  async function run(effect: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await effect()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Couldn’t complete this action.')
    } finally {
      setBusy(false)
    }
  }

  function accept(result: MaterialsWorkspace, message: string) {
    setWorkspace(result)
    setWorking(result.draft)
    setNotice(message)
    onSaved?.()
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!working) return
    if (working.questions.some(question => !question.criterion_ids.length)) {
      setError('Link each question to at least one criterion.')
      return
    }
    const linked = new Set(working.questions.flatMap(question => question.criterion_ids))
    if (working.criteria.some(criterion => !linked.has(criterion.id))) {
      setError('Link every criterion to at least one shared question.')
      return
    }
    void run(async () => accept(await preparationRequest<MaterialsWorkspace>(path + '/draft', token, 'PUT', {
      questions: working.questions, criteria: working.criteria, expected_revision: expectedRevision,
    }), 'Draft saved.'))
  }

  function editCriterion(id: string, patch: Partial<Criterion>) {
    setWorking(previous => previous && {
      ...previous,
      criteria: previous.criteria.map(criterion => criterion.id === id ? { ...criterion, ...patch } : criterion),
    })
  }

  return <section className="staff-form staff-divider" aria-label="Shared interview materials">
    <h4>Shared interview materials</h4>
    <p role="status">{materialStatus[workspace.status]}</p>
    <div className="staff-inline-actions">
      {!working && <button type="button" className="staff-button" disabled={busy} onClick={() => {
        const criteria = [newCriterion(workspace.scale)]
        setWorking({ criteria, questions: [newQuestion(criteria)] })
      }}>Start manual draft</button>}
      <button type="button" className="staff-button" disabled={busy || generation.running} onClick={() => {
        if (workspace.draft && !window.confirm('Generate a replacement for the saved draft?')) return
        void run(() => generation.start(expectedRevision))
      }}>{generation.error ? 'Retry generation' : 'Generate shared draft'}</button>
      <button type="button" className="staff-button" disabled={busy} onClick={() => {
        if (!dirty || window.confirm('Discard unsaved materials and reload?')) reload()
      }}>Reload materials</button>
      <button type="button" className="staff-button" disabled={busy} onClick={() => void run(async () =>
        setCopySources(await preparationRequest<MaterialsCopySource[]>(path + '/copy-sources', token, 'GET')))}>
        Find approved materials to copy
      </button>
    </div>
    {generation.running && !generation.paused &&
      <p role="status" className="staff-feedback">Generating shared materials. You can continue preparing a manual draft.</p>}
    {generation.paused && <div className="staff-inline-actions">
      <p role="alert" className="staff-feedback staff-feedback--error">Could not check generation status.</p>
      <button type="button" className="staff-button" onClick={generation.resume}>Resume status checks</button>
    </div>}
    {generation.success && <div className="staff-inline-actions">
      <p role="status" className="staff-feedback">Generated a draft for review.</p>
      <button type="button" className="staff-button" disabled={busy} onClick={() => {
        if (!dirty || window.confirm('Discard unsaved materials and open the saved draft?')) reload()
      }}>Open generated draft</button>
    </div>}
    {generation.error && <p role="alert" className="staff-feedback staff-feedback--error">{generation.error}</p>}
    {copySources?.length === 0 && <p>No approved materials from another saved round in this vacancy.</p>}
    {copySources && copySources.length > 0 && <div className="staff-form">
      <label>Source for the new draft
        <select value={copySource} onChange={event => setCopySource(event.target.value)} disabled={busy}>
          <option value="">Choose a saved round</option>
          {copySources.map(source => <option key={source.id} value={source.id}>
            Plan {source.plan_version} · Round {source.round_number} · {source.title} · Materials v{source.version}
          </option>)}
        </select>
      </label>
      <div className="staff-inline-actions">
        <button type="button" className="staff-button" disabled={busy || !copySource} onClick={() => {
          if (working && !window.confirm('Replace this draft with the selected shared materials?')) return
          void run(async () => accept(await preparationRequest<MaterialsWorkspace>(path + '/copy', token, 'POST', {
            expected_revision: expectedRevision, source_materials_version_id: copySource,
          }), 'Materials copied to a draft for review.'))
        }}>Copy into draft</button>
      </div>
    </div>}
    {working && <form className="staff-form" onSubmit={save}>
      <fieldset disabled={busy} className="staff-form">
        <legend>Questions and scoring criteria</legend>
        {working.criteria.map((criterion, index) => <fieldset className="staff-form staff-interview-rounds__row" key={criterion.id}>
          <legend>Criterion {index + 1}</legend>
          <label>Criterion {index + 1} name
            <input required maxLength={120} value={criterion.label}
              onChange={event => editCriterion(criterion.id, { label: event.target.value })} />
          </label>
          <label>Criterion {index + 1} description
            <textarea required maxLength={500} rows={2} value={criterion.description}
              onChange={event => editCriterion(criterion.id, { description: event.target.value })} />
          </label>
          <details>
            <summary>Score descriptors</summary>
            {criterion.anchors.map(anchor => <label key={anchor.value}>
              {anchor.value} · {workspace.scale.options.find(option => option.value === anchor.value)?.label}
              <input required maxLength={500} value={anchor.descriptor} onChange={event =>
                editCriterion(criterion.id, { anchors: criterion.anchors.map(item =>
                  item.value === anchor.value ? { ...item, descriptor: event.target.value } : item) })}
                onInvalid={event => { event.currentTarget.closest('details')?.setAttribute('open', '') }} />
            </label>)}
          </details>
          <div className="staff-inline-actions">
            <button type="button" className="staff-button" disabled={working.criteria.length <= 1}
              aria-label={'Remove criterion ' + (index + 1)} onClick={() => setWorking({
                criteria: working.criteria.filter(item => item.id !== criterion.id),
                questions: working.questions.map(question => ({
                  ...question, criterion_ids: question.criterion_ids.filter(id => id !== criterion.id),
                })),
              })}>Remove</button>
          </div>
        </fieldset>)}
        <div className="staff-inline-actions">
          <button type="button" className="staff-button" disabled={working.criteria.length >= 8}
            onClick={() => setWorking({ ...working, criteria: [...working.criteria, newCriterion(workspace.scale)] })}>
            Add criterion
          </button>
        </div>
        <InterviewQuestions questions={working.questions} criteria={working.criteria} limit={20} label="Question"
          onChange={questions => setWorking({ ...working, questions })} />
        <div className="staff-inline-actions">
          <button type="submit" className="staff-button staff-button--primary" disabled={!dirty}>Save materials draft</button>
          <button type="button" className="staff-button" disabled={dirty || !workspace.draft || workspace.status === 'approved'}
            onClick={() => void run(async () => {
              const approved = await preparationRequest<ApprovedMaterials>(
                path + '/approve', token, 'POST', { expected_revision: expectedRevision },
              )
              setWorkspace({ ...workspace, status: 'approved', latest_approval: approved })
              setHistory(null)
              setNotice('Materials approved.')
              onSaved?.()
            })}>Approve materials</button>
        </div>
      </fieldset>
    </form>}
    {workspace.latest_approval && <details>
      <summary>Latest approved materials · v{workspace.latest_approval.version}</summary>
      <ApprovedMaterialsSummary version={workspace.latest_approval} />
    </details>}
    {workspace.latest_approval && <div className="staff-form">
      <div className="staff-inline-actions">
        <button type="button" className="staff-button" disabled={busy} onClick={() => void run(async () =>
          setHistory(await preparationRequest<VersionSummary[]>(path + '/versions', token, 'GET')))}>
          Load version history
        </button>
      </div>
      {history && <ul>{history.map(version => <li key={version.id}>
        <button type="button" className="staff-button" disabled={busy} onClick={() => void run(async () =>
          setOpenedVersion(await preparationRequest<ApprovedMaterials>(path + '/versions/' + version.id, token, 'GET')))}>
          Materials v{version.version} · Rubric v{version.rubric_version}
        </button>
      </li>)}</ul>}
      {openedVersion && <ApprovedMaterialsSummary version={openedVersion} />}
    </div>}
    {notice && <p role="status" className="staff-feedback">{notice}</p>}
    {error && <p role="alert" className="staff-feedback staff-feedback--error">{error}</p>}
  </section>
}

export default function RoundInterviewMaterials({ path, token, onSaved }: {
  path: string
  token: string
  onSaved?: () => void
}) {
  const { state, retry } = useCandidateResource<MaterialsWorkspace>(path, token)
  if (state.kind === 'loading') return <p role="status">Loading shared materials…</p>
  if (state.kind === 'error') return <div>
    <p role="alert">Couldn’t load shared materials.</p>
    <button type="button" className="staff-button" onClick={retry}>Try again</button>
  </div>
  return <ReadyMaterials key={path} initial={state.data} path={path} token={token} reload={retry} onSaved={onSaved} />
}
