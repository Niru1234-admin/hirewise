import { useCallback, useEffect, useRef, useState } from 'react'
import CvMatchScore from './CvMatchScore'
import CvProfileEditor from './CvProfileEditor'

type CvItem = { text: string; page: number }

export type ExtractedCv = {
  skills: CvItem[]
  qualifications: CvItem[]
  experience: CvItem[]
}

const reviewMessages = {
  unreadable_pdf: 'The submitted PDF could not be read.',
  no_text: 'No usable text could be extracted from the PDF, including OCR where applicable.',
  limits_exceeded: 'The submitted PDF exceeds the extraction limits.',
  instruction_like_text: 'The CV contains text that requires manual review.',
  unverified_details: 'Some extracted details could not be verified in the PDF.',
  no_details: 'The extractor found no supported profile details.',
}

export type ProfileResponse = {
  status: 'not_started' | 'parsed' | 'needs_review'
  profile: ExtractedCv | null
  review_reason: keyof typeof reviewMessages | null
  revision: string | null
  recruiter_corrected: boolean
  skills_review_required: boolean
}

type RequestMethod = 'GET' | 'POST'

type ProfileResult =
  | { kind: 'ready'; data: ProfileResponse }
  | { kind: 'error'; message: string; method: RequestMethod }

type ProfileState = ProfileResult | { kind: 'loading' | 'extracting' }

const emptyProfile: ExtractedCv = { skills: [], qualifications: [], experience: [] }

const categories = [
  { key: 'skills', label: 'Skills' },
  { key: 'qualifications', label: 'Qualifications' },
  { key: 'experience', label: 'Work experience and projects' },
] as const

// Group equivalent display text only. Retain all source pages and leave the
// persisted profile, matching evidence and editor's individual entries unchanged.
function groupEvidence(items: CvItem[]) {
  const groups = new Map<string, { text: string; pages: number[] }>()
  for (const item of items) {
    const key = item.text.trim().replace(/\s+/g, ' ').toLowerCase()
    const existing = groups.get(key)
    if (existing) {
      if (!existing.pages.includes(item.page)) existing.pages.push(item.page)
    } else {
      groups.set(key, { text: item.text, pages: [item.page] })
    }
  }
  return Array.from(groups, ([key, item]) => ({
    key,
    text: item.text,
    pages: [...item.pages].sort((a, b) => a - b),
  }))
}

const buttonClass =
  'rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2'

const requestErrors: Partial<Record<number, string>> = {
  401: 'Your session expired. Please sign in again.',
  403: 'This account does not have recruiter access.',
  404: 'The application or CV is unavailable.',
  409: 'The submitted CV changed. Try again to load its current details.',
}

export default function CvProfile({
  path,
  accessToken,
}: {
  path: string
  accessToken: string
}) {
  const [state, setState] = useState<ProfileState>({ kind: 'loading' })
  const [editing, setEditing] = useState(false)
  const [notice, setNotice] = useState('')
  const activeRequest = useRef<AbortController | null>(null)
  const editButton = useRef<HTMLButtonElement>(null)
  const restoreEditFocus = useRef(false)

  const request = useCallback((method: RequestMethod, receive: (result: ProfileResult) => void = setState) => {
    activeRequest.current?.abort()
    const controller = new AbortController()
    activeRequest.current = controller

    const unavailable = method === 'POST'
      ? 'Could not extract CV details. Try again.'
      : 'Could not load the CV profile. Try again.'

    return fetch(method === 'POST' ? path + '?retry_failed=true' : path, {
      method,
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: 'no-store',
      signal: controller.signal,
    }).then(async response => {

      if (controller.signal.aborted) return

      if (!response.ok) {
        receive({
          kind: 'error',
          message: requestErrors[response.status] ?? unavailable,
          method: response.status === 409 ? 'GET' : method,
        })
        return
      }

      const data: ProfileResponse = await response.json()
      if (!controller.signal.aborted) receive({ kind: 'ready', data })
    }).catch(() => {
      if (!controller.signal.aborted) {
        receive({ kind: 'error', message: unavailable, method })
      }
    })
  }, [path, accessToken])

  useEffect(() => {
    void request('GET')
    return () => activeRequest.current?.abort()
  }, [request])

  useEffect(() => {
    if (!editing && restoreEditFocus.current && editButton.current) {
      editButton.current.focus()
      restoreEditFocus.current = false
    }
  }, [editing, state])

  function startRequest(method: RequestMethod) {
    setState({ kind: method === 'POST' ? 'extracting' : 'loading' })
    void request(method)
  }

  function applyCorrection(data: ProfileResponse) {
    activeRequest.current?.abort()
    setState({ kind: 'ready', data })
    setEditing(false)
    setNotice('CV details saved.')
  }

  function reloadProfile(onError: (message: string) => void) {
    void request('GET', result => {
      if (result.kind === 'error') {
        onError(result.message)
        return
      }
      setState(result)
      setEditing(false)
    })
  }

  const data = state.kind === 'ready' ? state.data : null
  const profile = data?.profile

  return (
    <section className="staff-workflow-card space-y-3" aria-labelledby="cv-profile-title">
      <h2 id="cv-profile-title" className="font-semibold">
        {data?.recruiter_corrected ? 'Recruiter-corrected CV profile' : 'Extracted CV profile'}
      </h2>

      {notice && <p role="status">{notice}</p>}

      {state.kind === 'loading' && <p role="status">Loading CV profile…</p>}
      {state.kind === 'extracting' && (
        <p role="status">Extracting CV details. Large or scanned PDFs may take several minutes…</p>
      )}

      {state.kind === 'error' && (
        <div className="space-y-2">
          <p role="alert">{state.message}</p>
          <button type="button" className={buttonClass} onClick={() => startRequest(state.method)}>
            Try again
          </button>
        </div>
      )}

      {data?.status === 'not_started' && (
        <button type="button" className={buttonClass} onClick={() => startRequest('POST')}>
          Extract CV details
        </button>
      )}

      {data?.status === 'needs_review' && !editing && (
        <div className="space-y-2">
          <p role="status">
            <strong>Manual review needed.</strong>{' '}
            {data.review_reason && reviewMessages[data.review_reason]} Open the submitted CV.
          </p>
          {data.skills_review_required && data.revision && (
            <button type="button" className={buttonClass} onClick={() => setEditing(true)}>
              Enter CV details from the PDF
            </button>
          )}
          {data.review_reason !== 'instruction_like_text' && data.review_reason !== 'unreadable_pdf' && (
            <button type="button" className={buttonClass} onClick={() => startRequest('POST')}>
              Retry CV extraction
            </button>
          )}
        </div>
      )}

      {editing && data?.revision && (
        <CvProfileEditor
          path={path}
          accessToken={accessToken}
          profile={profile ?? emptyProfile}
          revision={data.revision}
          reviewRequired={data.skills_review_required}
          onSave={applyCorrection}
          onCancel={() => setEditing(false)}
          onReload={reloadProfile}
        />
      )}

      {data?.status === 'parsed' && data.revision && !editing && (
        <CvMatchScore
          key={data.revision}
          path={`${path}/match-score`}
          accessToken={accessToken}
          revision={data.revision}
          onReload={() => startRequest('GET')}
        />
      )}

      {data?.status === 'parsed' && profile && !editing && (
        <div className="staff-divider space-y-3">
          {data.skills_review_required && (
            <p className="text-sm">
              Skill verification needed. Check the submitted PDF for unsupported or omitted skills, then confirm the recorded skills.
            </p>
          )}
          <details className="space-y-3">
            <summary>{data.recruiter_corrected ? 'View recruiter-corrected details' : 'View extracted details'}</summary>
            {categories.map(({ key, label }) => (
              <div key={key}>
                <h3>{label}</h3>
                {profile[key].length === 0 ? (
                  <p className="text-sm">{data.recruiter_corrected ? 'No details recorded.' : 'No details extracted.'}</p>
                ) : (
                  <ul className="list-disc space-y-1 pl-5 text-sm">
                    {groupEvidence(profile[key]).map(item => (
                      <li className="[overflow-wrap:anywhere]" key={item.key}>
                        {item.text}{' '}
                        <span className="text-slate-600">
                          ({item.pages.length === 1 ? 'p.' : 'pp.'} {item.pages.join(', ')})
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </details>
          {data.revision && (
            <button
              type="button"
              ref={editButton}
              className={buttonClass}
              onClick={() => {
                restoreEditFocus.current = true
                setNotice('')
                setEditing(true)
              }}
            >
              {data.skills_review_required ? 'Review CV skills' : 'Review extracted CV'}
            </button>
          )}
        </div>
      )}
    </section>
  )
}
