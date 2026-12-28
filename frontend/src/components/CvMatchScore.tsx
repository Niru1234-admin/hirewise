import { useCallback, useEffect, useRef, useState } from 'react'
import CVMatchEvidence, { type MatchEvidenceVersion } from './CVMatchEvidence'

type Method = 'GET' | 'POST'

type MatchResult =
  | (MatchEvidenceVersion & {
      status: 'ready'
      criteria_version: number
      score: number
      matched_weight: number
      total_weight: number
    })
  | { status: 'not_scored'; cv_revision: string }
  | { status: 'outdated'; can_calculate: boolean; cv_revision?: string }
  | { status: 'profile_unavailable' | 'skills_review_required' | 'manual_screening' | 'no_approved_criteria' | 'unsupported_criteria' }

type ViewState =
  | { kind: 'pending'; method: Method }
  | { kind: 'error'; method: Method }
  | { kind: 'stale' }
  | { kind: 'loaded'; result: MatchResult }

const messages = {
  manual_screening: 'This application requires manual screening.',
  profile_unavailable: 'A parsed CV profile is required before scoring.',
  skills_review_required: 'Review and confirm the recorded CV skills before calculating coverage.',
  no_approved_criteria: 'Approve the vacancy criteria before calculating a score.',
  unsupported_criteria: 'Edit and reapprove the criteria. Use distinct job-related skills, without duplicate aliases or personal attributes.',
}

const buttonClass = 'rounded-md border px-3 py-2 text-sm font-medium focus-visible:outline-2'

export default function CvMatchScore({
  path,
  accessToken,
  revision,
  onReload,
}: {
  path: string
  accessToken: string
  revision: string
  onReload: () => void
}) {
  const [state, setState] = useState<ViewState>({ kind: 'pending', method: 'GET' })
  const activeRequest = useRef<AbortController | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  const request = useCallback((method: Method) => {
    activeRequest.current?.abort()
    const controller = new AbortController()
    activeRequest.current = controller

    return fetch(path, {
      method,
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: 'no-store',
      signal: controller.signal,
    }).then(async response => {
      if (!response.ok) throw new Error('Match score request failed.')

      const result: MatchResult = await response.json()
      if (controller.signal.aborted) return

      if ('cv_revision' in result && result.cv_revision && result.cv_revision !== revision) {
        setState({ kind: 'stale' })
      } else {
        setState({ kind: 'loaded', result })
      }
    }).catch(() => {
      if (!controller.signal.aborted) {
        setState({ kind: 'error', method })
      }
    })
  }, [path, accessToken, revision])

  useEffect(() => {
    void request('GET')
    return () => activeRequest.current?.abort()
  }, [request])

  function startRequest(method: Method) {
    heading.current?.focus()
    setState({ kind: 'pending', method })
    void request(method)
  }

  return (
    <section className="space-y-2" aria-labelledby="cv-match-title">
      <h3 id="cv-match-title" ref={heading} tabIndex={-1} className="font-semibold">
        CV match score
      </h3>

      {state.kind === 'pending' && (
        <p role="status">
          {state.method === 'POST' ? 'Calculating match score…' : 'Loading match score…'}
        </p>
      )}

      {state.kind === 'error' && (
        <>
          <p role="alert">Could not load the match score.</p>
          <button type="button" onClick={() => startRequest(state.method)}>
            {state.method === 'POST' ? 'Calculate match score' : 'Try again'}
          </button>
        </>
      )}

      {state.kind === 'stale' && (
        <>
          <p role="status">The CV profile has changed. Reload it to view its match score.</p>
          <button type="button" className={buttonClass} onClick={onReload}>
            Reload CV profile
          </button>
        </>
      )}

      {state.kind === 'loaded' && (
        state.result.status === 'ready' ? (
          <>
            <p className="staff-score" role="status">
              <strong>{state.result.score}%</strong> documented skill coverage
            </p>
            <p className="text-sm">
              {state.result.scorer_version === 'vacancy-weights-v1'
                ? 'The score is the sum of the approved weights supported by verified evidence.'
                : 'Coverage uses 2 points for must-have skills and 1 point for nice-to-have skills.'}
              {' '}Use CV coverage for shortlisting only.
            </p>
            <p className="text-sm">
              Review the recorded skills against the original CV and assess suitability independently.
              Missing evidence does not establish that a candidate lacks a skill.
            </p>
            <p className="text-sm">Approved criteria version {state.result.criteria_version}</p>
            {state.result.cv_revision === revision && (
              <CVMatchEvidence
                key={[
                  path,
                  state.result.cv_revision,
                  state.result.criteria_version_id,
                  state.result.scorer_version,
                ].join(':')}
                path={`${path}/evidence`}
                accessToken={accessToken}
                match={state.result}
                onReloadMatch={() => startRequest('GET')}
              />
            )}
          </>
        ) : state.result.status === 'outdated' ? (
          <>
            <p role="status">The previous score is outdated. The vacancy criteria or weights changed.</p>
            {state.result.can_calculate && <button type="button" className={buttonClass}
              onClick={() => startRequest('POST')}>Recalculate match score</button>}
          </>
        ) : state.result.status === 'not_scored' ? (
          <>
            <p role="status">Coverage has yet to be calculated for these versions.</p>
            <button
              type="button"
              className={buttonClass + ' staff-button--primary'}
              onClick={() => startRequest('POST')}
            >
              Calculate match score
            </button>
          </>
        ) : (
          <p role="status">{messages[state.result.status]}</p>
        )
      )}
    </section>
  )
}
