import { useEffect, useRef, useState, type SubmitEvent } from 'react'
import CvUpload from './CvUpload'
import CvUploadPreview from './CvUploadPreview'
import { CandidateBackLink, CandidatePageHeading } from './CandidatePageParts'
import { CandidatePortalIcon } from './CandidatePortalLayout'
import { applicationPath, candidatePages, vacancyPath } from './candidateRoutes'
import { aiTransparencyContent } from './aiTransparencyContent'

export type CandidateName = { firstName: string; lastName: string }

type ApplicationFormProps = {
  vacancyId: string
  vacancyTitle: string
  accessToken: string
  candidateName: CandidateName
  onVacancyUnavailable?: () => void
}

type SubmissionState =
  | { kind: 'idle' }
  | { kind: 'closed'; message: string }
  | { kind: 'duplicate' }
  | { kind: 'error'; message: string }
  | { kind: 'success'; applicationId: string }

const aiNoticeVersion = '2026-12-27-v1'
type VerifiedUpload = { uploadId: string; pageCount: number }

const MAX_FILE_BYTES = 5 * 1024 * 1024
const sessionExpired = 'Your session has expired. Please sign in again.'
const vacancyClosed = 'Applications for this role have closed.'

const uploadErrors: Record<number, string> = {
  401: sessionExpired,
  408: 'The upload timed out. Please try again.',
  413: 'Your PDF must be 5 MiB or smaller.',
  415: 'Choose a valid PDF file.',
  422: 'Choose a readable, unencrypted PDF without forms or active content.',
  503: 'Uploads are temporarily unavailable. Please try again.',
}

const errorMessages: Record<string, string> = {
  submission_conflict: 'We couldn’t accept this submission. Contact the hiring team if you need help.',
  vacancy_closed: vacancyClosed,
  vacancy_not_found: 'This vacancy is no longer available.',
  upload_unavailable: 'Your CV upload is unavailable. Submit again to retry the upload.',
  service_unavailable: 'Applications are temporarily unavailable. Please try again.',
}

function validateFile(file: File): string | undefined {
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    return 'Choose a PDF file.'
  }

  if (file.size === 0) {
    return 'This file is empty. Choose a PDF that contains your CV.'
  }

  if (file.size > MAX_FILE_BYTES) {
    return 'Your PDF must be 5 MiB or smaller.'
  }
}

async function uploadCv(url: string, accessToken: string, file: File) {
  const body = new FormData()
  body.append('cv', file)

  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: { Authorization: `Bearer ${accessToken}` },
      body,
    })

    if (response.status === 409 || response.status === 404) {
      return { kind: 'closed', message: vacancyClosed } as const
    }

    if (response.status !== 201) {
      return {
        kind: 'error',
        message: uploadErrors[response.status] ?? 'The upload failed. Please try again.',
      } as const
    }

    const result: unknown = await response.json()
    if (
      typeof result !== 'object' ||
      result === null ||
      !('upload_id' in result) ||
      typeof result.upload_id !== 'string' ||
      !result.upload_id ||
      !('page_count' in result) ||
      typeof result.page_count !== 'number' || !Number.isInteger(result.page_count) ||
      result.page_count < 1 || result.page_count > 20
    ) {
      throw new Error('Unexpected upload response')
    }

    return { kind: 'uploaded', uploadId: result.upload_id, pageCount: result.page_count } as const
  } catch {
    return { kind: 'error', message: 'We could not confirm the upload. Please try again.' } as const
  }
}

function readErrorCode(body: unknown): string {
  if (typeof body !== 'object' || body === null || !('detail' in body)) {
    return ''
  }

  const detail = body.detail

  if (typeof detail === 'object' && detail !== null && 'code' in detail) {
    return typeof detail.code === 'string' ? detail.code : ''
  }

  return ''
}

function readApplicationId(body: unknown): string | null {
  if (
    typeof body === 'object' &&
    body !== null &&
    'application_id' in body &&
    typeof body.application_id === 'string' &&
    'status' in body &&
    body.status === 'submitted'
  ) {
    return body.application_id
  }

  return null
}

export default function ApplicationForm({
  vacancyId,
  vacancyTitle,
  accessToken,
  candidateName,
  onVacancyUnavailable,
}: ApplicationFormProps) {
  const [upload, setUpload] = useState<VerifiedUpload | null>(null)
  const [showPreview, setShowPreview] = useState(false)
  const [preparingPreview, setPreparingPreview] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [submission, setSubmission] = useState<SubmissionState>({ kind: 'idle' })

  const [isSubmitting, setIsSubmitting] = useState(false)

  const submitting = useRef(false)
  const confirmation = useRef<HTMLDivElement>(null)
  const detailsHref = vacancyPath(vacancyId)
  const vacancyUrl = '/api/vacancies/' + encodeURIComponent(vacancyId)
  const selectedFileError = file ? validateFile(file) : undefined

  useEffect(() => {
    if (submission.kind === 'success') confirmation.current?.focus()
  }, [submission.kind])

  function handleFileChange(nextFile: File | null) {
    if (submitting.current) return

    setFile(nextFile)
    setUpload(null)
    setShowPreview(false)
    setSubmission({ kind: 'idle' })
  }

  async function openPreview() {
    if (submitting.current || !file || selectedFileError) return
    if (upload) {
      setShowPreview(true)
      return
    }

    submitting.current = true
    setPreparingPreview(true)
    setSubmission({ kind: 'idle' })
    try {
      const result = await uploadCv(vacancyUrl + '/cv-uploads', accessToken, file)
      if (result.kind === 'uploaded') {
        setUpload(result)
        setShowPreview(true)
      } else {
        setSubmission(result)
        if (result.kind === 'closed') onVacancyUnavailable?.()
      }
    } finally {
      submitting.current = false
      setPreparingPreview(false)
    }
  }

  async function submitApplication(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()

    if (submitting.current || !event.currentTarget.reportValidity()) return

    const formData = new FormData(event.currentTarget)
    const value = (name: string) => String(formData.get(name) ?? '').trim()
    const formValues = {
      first_name: value('first_name'),
      last_name: value('last_name'),
      email: value('email'),
      phone_number: value('phone_number') || null,
      cover_letter: value('cover_letter') || null,
      linkedin_url: value('linkedin_url') || null,
      ai_consent: value('ai_consent'),
      ai_notice_version: aiNoticeVersion,
    }

    if (!formValues.first_name || !formValues.last_name || !formValues.email) {
      setSubmission({ kind: 'error', message: 'Enter your first name, last name, and email.' })
      return
    }

    const fileError = file ? validateFile(file) : 'Choose a PDF file.'
    if (!file || fileError) {
      setSubmission({ kind: 'error', message: fileError ?? 'Choose a PDF file.' })
      return
    }

    submitting.current = true
    setIsSubmitting(true)
    setSubmission({ kind: 'idle' })

    try {
      let currentUploadId = upload?.uploadId

      if (!currentUploadId) {
        const upload = await uploadCv(`${vacancyUrl}/cv-uploads`, accessToken, file)
        if (upload.kind !== 'uploaded') {
          setSubmission(upload)

          if (upload.kind === 'closed') {
            onVacancyUnavailable?.()
          }

          return
        }
        currentUploadId = upload.uploadId
        setUpload(upload)
      }

      const response = await fetch(
        `${vacancyUrl}/applications`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${accessToken}`,
          },
          body: JSON.stringify({
            ...formValues,
            upload_id: currentUploadId,
          }),
        },
      )

      const body: unknown = await response.json().catch(() => null)

      if (response.status === 401) {
        setSubmission({ kind: 'error', message: sessionExpired })
        return
      }

      if (!response.ok) {
        const code = readErrorCode(body)
        if (code === 'already_applied') {
          setSubmission({ kind: 'duplicate' })
          return
        }
        const message =
          errorMessages[code] ??
          (response.status === 422
            ? 'Check your application details and try again.'
            : 'We couldn’t submit your application. Please try again.')

        if (code === 'vacancy_closed' || code === 'vacancy_not_found') {
          setSubmission({ kind: 'closed', message })
          onVacancyUnavailable?.()
          return
        }

        if (code === 'upload_unavailable') {
          setUpload(null)
          setShowPreview(false)
        }

        setSubmission({ kind: 'error', message })
        return
      }

      const applicationId = readApplicationId(body)
      if (!applicationId) {
        throw new Error('Unexpected application response')
      }

      setSubmission({ kind: 'success', applicationId })
    } catch {
      setSubmission({
        kind: 'error',
        message: 'We couldn’t confirm your submission. Please try again.',
      })
    } finally {
      submitting.current = false
      setIsSubmitting(false)
    }
  }

  if (submission.kind === 'success') {
    return (
      <div className="candidate-page" ref={confirmation} tabIndex={-1}>
        <CandidatePageHeading title="Application submitted" />
        <section className="candidate-page__panel candidate-page__stack candidate-page__narrow candidate-page__confirmation">
          <span className="candidate-page__success-icon"><CandidatePortalIcon name="check" /></span>
          <h2>{vacancyTitle}</h2>
          <p role="status">Your CV and application have been received. Track your application to see its current status.</p>
          <div className="candidate-page__actions candidate-page__form-footer">
            <a className="candidate-page__button candidate-page__button--primary" href={applicationPath(submission.applicationId)}>Track application</a>
            <a className="candidate-page__button" href={candidatePages.jobs}>Browse jobs</a>
          </div>
        </section>
      </div>
    )
  }

  if (submission.kind === 'closed') {
    return <div className="candidate-page">
      <CandidateBackLink href={candidatePages.jobs}>Jobs</CandidateBackLink>
      <p role="alert">{submission.message}</p>
    </div>
  }

  if (submission.kind === 'duplicate') {
    return <div className="candidate-page">
      <CandidateBackLink href={detailsHref}>Job details</CandidateBackLink>
      <CandidatePageHeading title="Already applied"><p>{vacancyTitle}</p></CandidatePageHeading>
      <div className="candidate-page__panel candidate-page__stack candidate-page__narrow">
        <p role="status">You have already applied for this role.</p>
        <a className="candidate-page__button candidate-page__button--primary" href={candidatePages.applications}>View my applications</a>
      </div>
    </div>
  }

  return (
    <div className="candidate-page">
      <CandidateBackLink href={detailsHref}>Job details</CandidateBackLink>
      <CandidatePageHeading title="Apply for this job"><p>{vacancyTitle}</p></CandidatePageHeading>
      <div className="candidate-page__columns candidate-page__columns--vacancy">
        <form className="candidate-page__panel" onSubmit={submitApplication}
          onInvalid={event => {
            const details = (event.target as HTMLElement).closest('details')
            if (details) details.open = true
          }}>
          <fieldset className="candidate-page__form" disabled={isSubmitting || preparingPreview}>
            <legend className="sr-only">Application details</legend>
            <CvUpload file={file} onFileChange={handleFileChange} error={selectedFileError} />
            {file && !selectedFileError && !showPreview && (
              <div className="candidate-page__actions">
                <button className="candidate-page__button" type="button" onClick={() => void openPreview()}>
                  {preparingPreview ? 'Checking PDF...' : 'Preview selected CV'}
                </button>
              </div>
            )}
            {showPreview && upload && (
              <CvUploadPreview key={upload.uploadId} path={vacancyUrl + '/cv-uploads/' + upload.uploadId}
                pageCount={upload.pageCount} accessToken={accessToken} onClose={() => setShowPreview(false)} />
            )}
            <div className="candidate-page__form-section candidate-page__stack">
              <h2>Contact details</h2>
              <div className="candidate-page__pair">
                <label>First name *<input className="candidate-page__field" name="first_name"
                  autoComplete="given-name" defaultValue={candidateName.firstName} maxLength={100} required /></label>
                <label>Last name *<input className="candidate-page__field" name="last_name"
                  autoComplete="family-name" defaultValue={candidateName.lastName} maxLength={100} required /></label>
              </div>
              <label>Email *<input className="candidate-page__field" name="email" type="email"
                autoComplete="email" maxLength={254} required /></label>
              <details className="candidate-page__optional">
                <summary>Additional details (optional)</summary>
                <div className="candidate-page__stack">
                  <label>Phone number<input className="candidate-page__field" name="phone_number"
                    type="tel" autoComplete="tel" maxLength={40} /></label>
                  <label>Cover letter<textarea className="candidate-page__field" name="cover_letter" rows={5} maxLength={4000} /></label>
                  <label>LinkedIn profile URL<input className="candidate-page__field" name="linkedin_url" type="url"
                    autoComplete="url" maxLength={500} /></label>
                </div>
              </details>
            </div>
            <div className="candidate-page__form-section">
              <fieldset className="candidate-page__notice candidate-page__stack">
                <legend>AI screening consent *</legend>
                <p>If you allow AI processing for this application, HireWise can extract details from your CV
                  and compare verified skills with the vacancy criteria to support shortlisting.
                  If you decline, a recruiter will assess your CV manually. You can submit with either choice.
                  Recruiters make the decisions. {aiTransparencyContent.retention}</p>
                <label><input type="radio" name="ai_consent" value="accepted" required /> Allow AI processing</label>
                <label><input type="radio" name="ai_consent" value="declined" required /> Decline AI processing</label>
              </fieldset>
            </div>
            <div className="candidate-page__form-section candidate-page__stack">
              <p>By submitting, you confirm this is your CV and you have read how your information is used.</p>
              {submission.kind === 'error' && <p className="candidate-page__error" role="alert">{submission.message}</p>}
              <div className="candidate-page__actions">
                <button className="candidate-page__button candidate-page__button--primary" type="submit"
                  disabled={isSubmitting || !file || Boolean(selectedFileError)}>
              {isSubmitting ? 'Submitting…' : 'Submit Application'}
                </button>
                {!isSubmitting && <a className="candidate-page__button" href={detailsHref}>Cancel</a>}
              </div>
              {!file && <p>Attach a PDF and complete the required details.</p>}
            </div>
          </fieldset>
        </form>
        <aside className="candidate-page__panel candidate-page__stack candidate-page__side candidate-page__apply-summary">
          <h2>{vacancyTitle}</h2><p>Surge Global</p>
          <a className="candidate-page__text-link" href={detailsHref}>View job details</a>
        </aside>
      </div>
    </div>
  )
}
