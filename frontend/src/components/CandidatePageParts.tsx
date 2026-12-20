import type { ReactNode } from 'react'
import { CandidatePortalIcon } from './CandidatePortalLayout'

const shortDate = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'Asia/Colombo' })
const longDate = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'Asia/Colombo' })
const deadlineDate = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Colombo' })

export function CandidateDate({ value, format = 'date' }: { value?: string | null; format?: 'short' | 'date' | 'deadline' }) {
  if (!value) return null
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return null
  const formatter = format === 'short' ? shortDate : format === 'deadline' ? deadlineDate : longDate
  return <time dateTime={value}>{formatter.format(date)}</time>
}

export function CandidatePageHeading({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="candidate-page__heading"><h1>{title}</h1>{children}</header>
}

export function CandidateBackLink({ href, children }: { href: string; children: ReactNode }) {
  return <a className="candidate-page__text-link candidate-page__back" href={href}>
    <CandidatePortalIcon name="left" />{children}
  </a>
}

export function CandidatePageError({ children, retry }: { children: ReactNode; retry?: () => void }) {
  return <div className="candidate-page__panel candidate-page__feedback">
    <p role="alert">{children}</p>
    {retry && <button type="button" className="candidate-page__button" onClick={retry}>Try again</button>}
  </div>
}
