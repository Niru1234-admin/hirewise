// Adapted from Untitled UI React's gray color Badge. See frontend/UNTITLED-UI-LICENSE.
export function CandidateStatusBadge({ children }: { children: string }) {
  return (
    <span className="candidate-dashboard__badge flex w-max max-w-full items-center rounded-md px-2 py-0.5 text-sm font-medium ring-1 ring-inset">
      {children}
    </span>
  )
}
