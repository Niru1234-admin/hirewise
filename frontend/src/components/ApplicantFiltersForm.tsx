import type { FormEvent, ReactNode } from 'react'

const stages = [
  ['submitted', 'Submitted'],
  ['screening', 'Screening'],
  ['shortlisted', 'Shortlisted'],
  ['rejected', 'Rejected'],
  ['withdrawn', 'Withdrawn'],
] as const

type Props = {
  vacancyControl: ReactNode
  sortControl: ReactNode
  reviewControl: ReactNode
  onApply: (query: string) => void
  onClear: () => void
}

export default function ApplicantFiltersForm({ vacancyControl, sortControl, reviewControl, onApply, onClear }: Props) {
  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const params = new URLSearchParams()
    for (const key of ['q', 'stage', 'skill']) {
      const value = fields.get(key)
      if (typeof value === 'string' && value.trim()) params.set(key, value.trim())
    }
    onApply(params.toString())
  }

  return (
    <form aria-label="Filter applicants" onSubmit={applyFilters} onReset={onClear}
      className="staff-panel staff-filters staff-applicant-filters">
      {vacancyControl}
      <label>Applicant name<input name="q" type="search" maxLength={120} placeholder="Search by name" /></label>
      <label>Verified CV skill<input name="skill" type="search" maxLength={100} placeholder="e.g. SQL" /></label>
      <label>Stage<select name="stage" defaultValue="">
        <option value="">All stages</option>
        {stages.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      {sortControl}
      <div className="staff-inline-actions">
        <button type="submit" className="staff-button">Apply filters</button>
        <button type="reset" className="staff-link">Clear filters</button>
      </div>
      {reviewControl}
    </form>
  )
}
