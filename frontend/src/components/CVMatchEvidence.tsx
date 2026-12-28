import { useCallback, useEffect, useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import { StaffTable } from './StaffPortalLayout'

export type MatchEvidenceVersion = {
  cv_revision: string
  criteria_version_id: string
  scorer_version: string
}

type GapBasis = 'candidate_confirmation' | 'skills_assessment'
type EvidenceStatus = 'supported' | 'missing_evidence' | 'confirmed_gap'

type EvidenceRow = {
  criterion: string
  priority: 'must_have' | 'nice_to_have'
  status: EvidenceStatus
  weight: number
  matched_weight: number
  pages: number[]
  references: { page: number; text: string }[]
  context_references?: { page: number; text: string }[]
  more_context_references?: boolean
  gap_review: { basis: GapBasis; confirmed_at: string } | null
}

type EvidenceResult =
  | (MatchEvidenceVersion & { status: 'ready'; evidence: EvidenceRow[] })
  | { status: 'not_scored' | 'profile_unavailable' | 'skills_review_required' | 'no_approved_criteria' | 'unsupported_criteria' }

type ReviewChange = {
  criterion: string
  expected_basis: GapBasis | null
  basis: GapBasis | null
}

type ViewState =
  | { kind: 'loading' | 'stale' | 'error' }
  | { kind: 'ready'; evidence: EvidenceRow[] }

const statusLabels: Record<EvidenceStatus, string> = {
  supported: 'Recorded skill evidence found',
  missing_evidence: 'Missing CV evidence',
  confirmed_gap: 'Confirmed skill gap',
}

const basisLabels: Record<GapBasis, string> = {
  candidate_confirmation: 'Candidate confirmation',
  skills_assessment: 'Skills assessment',
}

const buttonClass =
  'rounded-md border px-3 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-60'

export default function CVMatchEvidence({
  path,
  accessToken,
  match,
  onReloadMatch,
}: {
  path: string
  accessToken: string
  match: MatchEvidenceVersion
  onReloadMatch: () => void
}) {
  const { cv_revision, criteria_version_id, scorer_version } = match
  const titleId = useId()
  const heading = useRef<HTMLHeadingElement>(null)
  const activeRequest = useRef<AbortController | null>(null)
  const [view, setView] = useState<ViewState>({ kind: 'loading' })
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [notice, setNotice] = useState('')

  const request = useCallback((change?: ReviewChange) => {
    activeRequest.current?.abort()
    const controller = new AbortController()
    activeRequest.current = controller

    return fetch(path, {
      method: change ? 'PATCH' : 'GET',
      headers: {
        Authorization: `Bearer ${accessToken}`,
        ...(change && { 'Content-Type': 'application/json' }),
      },
      body: change && JSON.stringify({
        cv_revision, criteria_version_id, scorer_version, ...change,
      }),
      cache: 'no-store',
      signal: controller.signal,
    }).then(async response => {
      if (controller.signal.aborted) return
      if (response.status === 409) {
        setView({ kind: 'stale' })
        return
      }
      if (!response.ok) throw new Error('Evidence request failed.')

      const result: EvidenceResult = await response.json()
      if (controller.signal.aborted) return
      if (
        result.status !== 'ready' || result.cv_revision !== cv_revision ||
        result.criteria_version_id !== criteria_version_id || result.scorer_version !== scorer_version
      ) {
        setView({ kind: 'stale' })
        return
      }

      setView({ kind: 'ready', evidence: result.evidence })
      if (change) {
        setNotice(change.basis ? 'Skill gap confirmed.' : 'Skill gap confirmation cleared.')
      }
    }).catch(() => {
      if (controller.signal.aborted) return
      if (change) {
        setSaveError('Could not save the skill review. Try again.')
      } else {
        setView({ kind: 'error' })
      }
    }).finally(() => {
      if (!controller.signal.aborted) setSaving(false)
    })
  }, [path, accessToken, cv_revision, criteria_version_id, scorer_version])

  useEffect(() => {
    void request()
    return () => activeRequest.current?.abort()
  }, [request])

  function saveReview(row: EvidenceRow, basis: GapBasis | null) {
    heading.current?.focus()
    setSaving(true)
    setSaveError('')
    setNotice('')
    void request({ criterion: row.criterion, basis, expected_basis: row.gap_review?.basis ?? null })
  }

  function confirmReview(event: FormEvent<HTMLFormElement>, row: EvidenceRow) {
    event.preventDefault()
    const basis = new FormData(event.currentTarget).get('basis')
    if (basis === 'candidate_confirmation' || basis === 'skills_assessment') {
      saveReview(row, basis)
    }
  }

  return (
    <section className="space-y-2 border-t pt-3" aria-labelledby={titleId}>
      <h4 id={titleId} ref={heading} tabIndex={-1} className="font-semibold">
        Skill evidence
      </h4>
      {view.kind === 'loading' && <p role="status">Loading skill evidence…</p>}
      {view.kind === 'error' && (
        <div className="space-y-2">
          <p role="alert">Could not load skill evidence.</p>
          <button
            type="button"
            className={buttonClass}
            onClick={() => {
              heading.current?.focus()
              setView({ kind: 'loading' })
              void request()
            }}
          >
            Retry evidence
          </button>
        </div>
      )}
      {view.kind === 'stale' && (
        <div className="space-y-2">
          <p role="status">The saved score or skill review changed.</p>
          <button type="button" className={buttonClass} onClick={onReloadMatch}>
            Reload score
          </button>
        </div>
      )}
      {saving && <p role="status">Saving skill review…</p>}
      {notice && <p role="status">{notice}</p>}
      {saveError && <p role="alert">{saveError}</p>}
      {view.kind === 'ready' && (
        <StaffTable label="Skill evidence">
          <thead>
            <tr>
              <th scope="col" className="min-w-28">Skill</th>
              <th scope="col">Result</th>
              <th scope="col">Points</th>
              <th scope="col" className="min-w-44">Evidence</th>
              <th scope="col" className="min-w-36">Review</th>
            </tr>
          </thead>
          <tbody>{view.evidence.map(row => (
            <tr key={row.criterion}>
              <th scope="row">
                {row.criterion}<small>{row.priority === 'must_have' ? 'Required' : 'Preferred'}</small>
              </th>
              <td><span className="staff-badge" data-tone={row.status === 'supported' ? 'positive' : 'warning'}>{statusLabels[row.status]}</span></td>
              <td>{match.scorer_version === 'vacancy-weights-v1'
                ? (row.matched_weight / 100).toFixed(2) + '% / ' + (row.weight / 100).toFixed(2) + '%'
                : row.matched_weight + '/' + row.weight}</td>
              <td>
                {row.references.length > 0 && (
                  <ul className="list-disc space-y-1 pl-5">
                    {row.references.map(reference => (
                      <li className="[overflow-wrap:anywhere]" key={`${reference.page}:${reference.text}`}>
                        {reference.text} (PDF page {reference.page})
                      </li>
                    ))}
                  </ul>
                )}
                {row.pages.some(page => !row.references.some(reference => reference.page === page)) && (
                  <p>See the submitted CV ({row.pages.map(page => `PDF page ${page}`).join(', ')}).</p>
                )}
                {row.context_references?.length ? (
                  <div className="mt-2 space-y-1">
                    <p className="font-medium">Work or project mentions for recruiter review</p>
                    <p>This context earns zero points. Verify the mentions against the PDF before editing the CV skills.</p>
                    <ul className="list-disc space-y-1 pl-5">
                      {row.context_references.map(reference => (
                        <li className="[overflow-wrap:anywhere]" key={`${reference.page}:${reference.text}`}>
                          {reference.text} (PDF page {reference.page})
                        </li>
                      ))}
                    </ul>
                    {row.more_context_references && <p>See the original CV for additional mentions.</p>}
                  </div>
                ) : row.references.length === 0 && row.pages.length === 0 && <span>—</span>}
              </td>
              <td>
                {row.status === 'missing_evidence' && (
                  <details>
                    <summary className="cursor-pointer focus-visible:outline-2">
                      Confirm gap
                    </summary>
                    <p className="mt-2">
                      Record a gap after direct candidate confirmation or a skills assessment.
                    </p>
                    <form className="mt-2 space-y-2" onSubmit={event => confirmReview(event, row)}>
                      <label className="block">
                        Confirmation source
                        <select
                          name="basis"
                          defaultValue=""
                          required
                          disabled={saving}
                          className="mt-1 block max-w-full rounded-md border px-2 py-1"
                        >
                          <option value="" disabled>Select a source</option>
                          <option value="candidate_confirmation">Candidate confirmation</option>
                          <option value="skills_assessment">Skills assessment</option>
                        </select>
                      </label>
                      <button type="submit" className={buttonClass} disabled={saving}>
                        Confirm skill gap
                      </button>
                    </form>
                  </details>
                )}
                {row.gap_review && (
                  <>
                    <p>Confirmation source — {basisLabels[row.gap_review.basis]}</p>
                    <button
                      type="button"
                      className={buttonClass}
                      disabled={saving}
                      onClick={() => saveReview(row, null)}
                    >
                      Clear confirmation
                    </button>
                  </>
                )}
                {row.status === 'supported' && <span>—</span>}
              </td>
            </tr>
          ))}</tbody>
        </StaffTable>
      )}
    </section>
  )
}
