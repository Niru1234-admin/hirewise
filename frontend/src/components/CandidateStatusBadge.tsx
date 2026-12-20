// Adapted from Untitled UI React's gray color Badge. See frontend/UNTITLED-UI-LICENSE.
export function CandidateStatusBadge({ children, status }: { children: string; status?: string }) {
  return (
    <span className="candidate-page__status" data-status={status}>
      {children}
    </span>
  )
}
