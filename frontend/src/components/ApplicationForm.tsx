import { useRef, useState, type SubmitEvent } from 'react'
import CvUpload from './CvUpload'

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
  | { kind: 'error'; message: string }
  | { kind: 'success'; applicationId: string }

const MAX_FILE_BYTES = 5 * 1024 * 1024
const sessionExpired = 'Your session has expired. Please sign in again.'
const vacancyClosed = 'Applications for this role have closed.'

const uploadErrors: Record<number, string> = {
  401: sessionExpired,
  413: 'Your PDF must be 5 MiB or smaller.',
  415: 'Choose a valid PDF file.',
  422: 'Choose a readable PDF that contains your CV.',
  503: 'Uploads are temporarily unavailable. Please try again.',
}

const errorMessages: Record<string, string> = {
  already_applied: 'You have already applied for this role.',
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
      !result.upload_id
    ) {
      throw new Error('Unexpected upload response')
    }

    return { kind: 'uploaded', uploadId: result.upload_id } as const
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
  const [uploadId, setUploadId] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [submission, setSubmission] = useState<SubmissionState>({ kind: 'idle' })

  const [isSubmitting, setIsSubmitting] = useState(false)

  const submitting = useRef(false)

  function handleFileChange(nextFile: File | null) {
    if (submitting.current) return

    setFile(nextFile)
    setUploadId(null)
    setSubmission({ kind: 'idle' })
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
      const vacancyUrl = `/api/vacancies/${encodeURIComponent(vacancyId)}`
      let currentUploadId = uploadId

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
        setUploadId(currentUploadId)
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
          setUploadId(null)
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

      <form onSubmit={submitApplication}>
        <fieldset disabled={isSubmitting}>
          <legend>Your details</legend>

          <label>
            First name
            <input name="first_name" autoComplete="given-name" defaultValue={candidateName.firstName} maxLength={100} required />
          </label>

          <label>
            Last name
            <input name="last_name" autoComplete="family-name" defaultValue={candidateName.lastName} maxLength={100} required />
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

          <CvUpload file={file} onFileChange={handleFileChange} />

          <button type="submit" disabled={isSubmitting}>
            {isSubmitting ? 'Submitting…' : 'Submit application'}
          </button>
        </fieldset>
      </form>

      {submission.kind === 'error' && <p role="alert">{submission.message}</p>}
    </section>
  )
}