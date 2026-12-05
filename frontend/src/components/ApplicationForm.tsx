import { useState, type SubmitEvent } from 'react'
import CvUpload from './CvUpload'

type ApplicationFormProps = {
  vacancyId: string
  vacancyTitle: string
  accessToken: string
}

type SubmissionState =
  | { kind: 'idle' }
  | { kind: 'closed'; message: string }
  | { kind: 'error'; message: string }
  | { kind: 'success'; applicationId: string }

const errorMessages: Record<string, string> = {
  already_applied: 'You have already applied for this role.',
  submission_conflict: 'We couldn’t accept this submission. Contact the hiring team if you need help.',
  vacancy_closed: 'Applications for this role have closed.',
  vacancy_not_found: 'This vacancy is no longer available.',
  upload_unavailable: 'Your CV upload is unavailable. Please upload your PDF again.',
  service_unavailable: 'Applications are temporarily unavailable. Please try again.',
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
}: ApplicationFormProps) {
  const [uploadId, setUploadId] = useState<string | null>(null)
  const [isUploading, setIsUploading] = useState(false)
  const [uploaderVersion, setUploaderVersion] = useState(0)
  const [submission, setSubmission] = useState<SubmissionState>({ kind: 'idle' })

  const [isSubmitting, setIsSubmitting] = useState(false)

  function handleUploadChange(id: string | null, uploading: boolean) {
    setUploadId(id)
    setIsUploading(uploading)
  }

  async function submitApplication(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()

    if (!uploadId || isUploading || isSubmitting) return
    setIsSubmitting(true)
    setSubmission({ kind: 'idle' })

    try {
      const formData = new FormData(event.currentTarget)
      const value = (name: string) => String(formData.get(name) ?? '').trim()

      const response = await fetch(
        `/api/vacancies/${encodeURIComponent(vacancyId)}/applications`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${accessToken}`,
          },
          body: JSON.stringify({
            first_name: value('first_name'),
            last_name: value('last_name'),
            email: value('email'),
            phone_number: value('phone_number') || null,
            cover_letter: value('cover_letter') || null,
            linkedin_url: value('linkedin_url') || null,
            upload_id: uploadId,
          }),
        },
      )

      const body: unknown = await response.json().catch(() => null)

      if (!response.ok) {
        const code = readErrorCode(body)
        const message =
          errorMessages[code] ??
          (response.status === 422
            ? 'Check your application details and try again.'
            : 'We couldn’t submit your application. Please try again.')

        if (code === 'vacancy_closed' || code === 'vacancy_not_found') {
          setSubmission({ kind: 'closed', message })
          return
        }

        if (code === 'upload_unavailable') {
          setUploadId(null)
          setUploaderVersion(version => version + 1)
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
      setIsSubmitting(false)
    }
  }

  if (submission.kind === 'success') {
    return (
      <section className="application-form" role="status">
        <h2>Application submitted</h2>
        <p>We received your application for {vacancyTitle}.</p>
        <p>Application reference <strong>{submission.applicationId}</strong></p>
      </section>
    )
  }

  if (submission.kind === 'closed') {
    return <p role="alert">{submission.message}</p>
  }

  return (
    <section className="application-form" aria-labelledby="apply-heading">
      <h2 id="apply-heading">Apply for this role</h2>

      <CvUpload
        key={uploaderVersion}
        vacancyId={vacancyId}
        accessToken={accessToken}
        locked={isSubmitting}
        onUploadChange={handleUploadChange}
      />

      <form onSubmit={submitApplication}>
        <fieldset disabled={isSubmitting}>
          <legend>Your details</legend>

          <label>
            First name
            <input name="first_name" autoComplete="given-name" maxLength={100} required />
          </label>

          <label>
            Last name
            <input name="last_name" autoComplete="family-name" maxLength={100} required />
          </label>

          <label>
            Email
            <input name="email" type="email" autoComplete="email" maxLength={254} required />
          </label>

          <label>
            Phone number (optional)
            <input name="phone_number" type="tel" autoComplete="tel" maxLength={40} />
          </label>

          <label>
            Cover letter (optional)
            <textarea name="cover_letter" rows={5} maxLength={4000} />
          </label>

          <label>
            LinkedIn profile URL (optional)
            <input
              name="linkedin_url"
              type="url"
              maxLength={500}
              placeholder="https://www.linkedin.com/in/your-profile"
            />
          </label>

          {!uploadId && <p>Upload your PDF CV before submitting.</p>}

          <button type="submit" disabled={!uploadId || isUploading || isSubmitting}>
            {isSubmitting ? 'Submitting…' : 'Submit application'}
          </button>
        </fieldset>
      </form>

      {submission.kind === 'error' && <p role="alert">{submission.message}</p>}
    </section>
  )
}