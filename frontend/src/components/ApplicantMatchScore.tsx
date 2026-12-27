export type ApplicantMatchStatus =
  | 'ready'
  | 'manual_screening'
  | 'outdated'
  | 'not_scored'
  | 'profile_unavailable'
  | 'skills_review_required'
  | 'no_approved_criteria'
  | 'unsupported_criteria'
  | 'score_unavailable'
  | 'withdrawn'

export type ApplicantMatchFields = {
  match_status: ApplicantMatchStatus
  match_score: number | null
  match_rank: number | null
  criteria_version: number | null
}

const statusText: Record<ApplicantMatchStatus, string> = {
  ready: 'Score unavailable',
  manual_screening: 'Manual screening',
  outdated: 'Score outdated',
  not_scored: 'Not scored yet',
  profile_unavailable: 'CV profile unavailable',
  skills_review_required: 'CV skill verification needed',
  no_approved_criteria: 'Criteria approval needed',
  unsupported_criteria: 'Criteria need correction and reapproval',
  score_unavailable: 'Score unavailable',
  withdrawn: 'Withdrawn',
}

export default function ApplicantMatchScore({
  applicant,
}: {
  applicant: Partial<ApplicantMatchFields> & { status?: string }
}) {
  const { match_score, match_rank, match_status, criteria_version, status } = applicant
  const matchStatus = status === 'withdrawn' ? 'withdrawn' : match_status ?? 'score_unavailable'

  if (matchStatus === 'ready' && match_score != null && match_rank != null) {
    return (
      <div className="space-y-1">
        <span className="font-medium">{match_score}% coverage (rank {match_rank})</span>
        {criteria_version != null && (
          <span className="block text-xs">Approved criteria v{criteria_version}</span>
        )}
      </div>
    )
  }

  return <span>{statusText[matchStatus]}</span>
}
