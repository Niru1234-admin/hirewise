import type { FormEvent } from 'react'

const STAGES = [
  ['submitted', 'Submitted'],
  ['screening', 'Screening'],
  ['shortlisted', 'Shortlisted'],
  ['rejected', 'Rejected'],
  ['withdrawn', 'Withdrawn'],
] as const

const fieldClass = 'min-w-0 w-full rounded-md border px-2 py-2 text-sm focus-visible:outline-2'
const buttonClass = 'rounded-md border px-3 py-2 text-sm focus-visible:outline-2'

type ApplicantFiltersFormProps = {
  onApply: (query: string) => void
  onClear: () => void
}

export default function ApplicantFiltersForm({ onApply, onClear }: ApplicantFiltersFormProps) {
  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const params = new URLSearchParams()

    for (const key of ['q', 'stage', 'skill']) {
      const value = fields.get(key)
      if (typeof value === 'string' && value.trim()) {
        params.set(key, value.trim())
      }
    }

    onApply(params.toString())
  }

  return (
    <form aria-label="Filter applicants" onSubmit={applyFilters} onReset={onClear} className="space-y-3">
      <div className="grid min-w-0 gap-3 sm:grid-cols-3">
        <label className="min-w-0 space-y-1 text-sm font-medium">
          <span className="block">Applicant name</span>
          <input name="q" type="search" maxLength={120} className={fieldClass} />
        </label>
        <label className="min-w-0 space-y-1 text-sm font-medium">
          <span className="block">Application stage</span>
          <select name="stage" defaultValue="" className={fieldClass}>
            <option value="">All stages</option>
            {STAGES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="min-w-0 space-y-1 text-sm font-medium">
          <span className="block">Verified CV skill</span>
          <input name="skill" type="search" maxLength={100} placeholder="Python" className={fieldClass} />
        </label>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={buttonClass}>Apply filters</button>
        <button type="reset" className={buttonClass}>Clear filters</button>
      </div>
    </form>
  )
}
