import { useCallback, useEffect, useRef, useState } from 'react'

type CvItem = { text: string; page: number }

type ExtractedCv = {
  skills: CvItem[]
  qualifications: CvItem[]
  experience: CvItem[]
}

const reviewMessages = {
  unreadable_pdf: 'The submitted PDF could not be read.',
  no_text: 'The submitted PDF has no selectable text.',
  limits_exceeded: 'The submitted PDF exceeds the extraction limits.',
  instruction_like_text: 'The CV contains text that requires manual review.',
  unverified_details: 'Some extracted details could not be verified in the PDF.',
  no_details: 'The extractor found no supported profile details.',
}

type ProfileResponse = {
  status: 'not_started' | 'parsed' | 'needs_review'
  profile: ExtractedCv | null
  review_reason: keyof typeof reviewMessages | null
}

type RequestMethod = 'GET' | 'POST'

type ProfileState =
  | { kind: 'loading' | 'extracting' }
  | { kind: 'ready'; data: ProfileResponse }
  | { kind: 'error'; message: string; method: RequestMethod }

const categories = [
  { key: 'skills', label: 'Skills' },
  { key: 'qualifications', label: 'Qualifications' },
  { key: 'experience', label: 'Work experience' },
] as const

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
  const activeRequest = useRef<AbortController | null>(null)

  const request = useCallback((method: RequestMethod) => {
    activeRequest.current?.abort()
    const controller = new AbortController()
    activeRequest.current = controller

    const unavailable = method === 'POST'
      ? 'Could not extract CV details. Try again.'
      : 'Could not load the CV profile. Try again.'

    return fetch(path, {
      method,
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: 'no-store',
      signal: controller.signal,
    }).then(async response => {

      if (controller.signal.aborted) return

      if (!response.ok) {
        setState({
          kind: 'error',
          message: requestErrors[response.status] ?? unavailable,
          method: response.status === 409 ? 'GET' : method,
        })
        return
      }

      const data: ProfileResponse = await response.json()
      if (!controller.signal.aborted) setState({ kind: 'ready', data })
    }).catch(() => {
      if (!controller.signal.aborted) {
        setState({ kind: 'error', message: unavailable, method })
      }
    })
  }, [path, accessToken])

  useEffect(() => {
    void request('GET')
    return () => activeRequest.current?.abort()
  }, [request])

  function startRequest(method: RequestMethod) {
    setState({ kind: method === 'POST' ? 'extracting' : 'loading' })
    void request(method)
  }

  const data = state.kind === 'ready' ? state.data : null
  const profile = data?.profile

  return (
    <section className="space-y-3 rounded-md border p-4" aria-labelledby="cv-profile-title">
      <h4 id="cv-profile-title" className="font-semibold">Extracted CV profile</h4>

      {state.kind === 'loading' && <p role="status">Loading CV profile…</p>}
      {state.kind === 'extracting' && (
        <p role="status">Extracting details from the submitted CV…</p>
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

      {data?.status === 'needs_review' && (
        <p role="status">
          <strong>Manual review needed.</strong>{' '}
          {data.review_reason && reviewMessages[data.review_reason]} Open the submitted CV.
        </p>
      )}

      {data?.status === 'parsed' && profile && (
        <div className="space-y-3">
          {categories.map(({ key, label }) => (
            <div key={key}>
              <h5 className="font-medium">{label}</h5>
              {profile[key].length === 0 ? (
                <p className="text-sm">No details extracted.</p>
              ) : (
                <ul className="list-disc space-y-1 pl-5 text-sm">
                  {profile[key].map((item, index) => (
                    <li className="[overflow-wrap:anywhere]" key={`${item.page}-${index}`}>
                      {item.text} <span className="text-slate-600">(p. {item.page})</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
