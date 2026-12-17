export type ApplicantMatchStatus =
  | 'ready'
  | 'not_scored'
  | 'profile_unavailable'
  | 'no_approved_criteria'
  | 'unsupported_criteria'
  | 'score_unavailable'

export type ApplicantMatchFields = {
  match_status: ApplicantMatchStatus
  match_score: number | null
  match_rank: number | null
  criteria_version: number | null
}

const statusText: Record<ApplicantMatchStatus, string> = {
  ready: 'Score unavailable',
  not_scored: 'Not scored yet',
  profile_unavailable: 'CV profile unavailable',
  no_approved_criteria: 'Criteria approval needed',
  unsupported_criteria: 'Criteria unsupported for scoring',
  score_unavailable: 'Score unavailable',
}

export default function ApplicantMatchScore({ applicant }: { applicant: Partial<ApplicantMatchFields> }) {
  const { match_score, match_rank, match_status, criteria_version } = applicant

  if (match_status === 'ready' && match_score != null && match_rank != null) {
    return (
      <div className="space-y-1">
        <span className="font-medium">{match_score}% (rank {match_rank})</span>
        {criteria_version != null && (
          <span className="block text-xs">Approved criteria v{criteria_version}</span>
        )}
      </div>
    )
  }

  return <span>{statusText[match_status ?? 'score_unavailable']}</span>
}
