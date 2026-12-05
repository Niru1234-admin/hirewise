import { useState, type SubmitEvent } from 'react'

const MAX_FILE_BYTES = 5 * 1024 * 1024

type CvUploadProps = {
  vacancyId: string
  accessToken: string
  locked: boolean
  onUploadChange: (uploadId: string | null, isUploading: boolean) => void
}

type UploadState =
  | { kind: 'idle' }
  | { kind: 'uploading' }
  | { kind: 'success'; filename: string }
  | { kind: 'error'; message: string }
  | { kind: 'closed' }

type UploadResponse = {
  upload_id: string
  filename: string
}

function isUploadResponse(value: unknown): value is UploadResponse {
  return (
    typeof value === 'object' &&
    value !== null &&
    'upload_id' in value &&
    typeof value.upload_id === 'string' &&
    'filename' in value &&
    typeof value.filename === 'string'
  )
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

export default function CvUpload({
  vacancyId,
  accessToken,
  locked,
  onUploadChange,
}: CvUploadProps) {
  const [file, setFile] = useState<File | null>(null)
  const [state, setState] = useState<UploadState>({ kind: 'idle' })

  async function uploadCv(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()

    if (!file || locked || state.kind === 'uploading' || state.kind === 'success') {
      return
    }

    const validationError = validateFile(file)
    if (validationError) {
      setState({ kind: 'error', message: validationError })
      return
    }

    setState({ kind: 'uploading' })
    onUploadChange(null, true)

    try {
      const body = new FormData()
      body.append('cv', file)

      const response = await fetch(
        `/api/vacancies/${encodeURIComponent(vacancyId)}/cv-uploads`,
        {
          method: 'POST',
          headers: { Authorization: `Bearer ${accessToken}` },
          body,
        },
      )

      if (response.status === 409 || response.status === 404) {
        setState({ kind: 'closed' })
        onUploadChange(null, false)
        return
      }

      if (response.status !== 201) {
        const messages: Record<number, string> = {
          401: 'Your session has expired. Please sign in again.',
          413: 'Your PDF must be 5 MiB or smaller.',
          415: 'Choose a valid PDF file.',
          422: 'Choose a readable PDF that contains your CV.',
          503: 'Uploads are temporarily unavailable. Please try again.',
        }

        setState({
          kind: 'error',
          message: messages[response.status] ?? 'The upload failed. Please try again.',
        })
        onUploadChange(null, false)
        return
      }

      const result: unknown = await response.json()
      if (!isUploadResponse(result)) {
        throw new Error('Unexpected upload response')
      }

      setState({ kind: 'success', filename: result.filename })
      onUploadChange(result.upload_id, false)
    } catch {
      setState({
        kind: 'error',
        message: 'We could not confirm the upload. Please try again.',
      })
      onUploadChange(null, false)
    }
  }

  if (state.kind === 'closed') {
    return <p role="status">This vacancy is no longer accepting CV uploads.</p>
  }

  return (
    <section className="cv-upload" aria-labelledby="cv-upload-heading">
      <h2 id="cv-upload-heading">Upload your CV</h2>

      <form onSubmit={uploadCv}>
        <label htmlFor="candidate-cv">CV file</label>
        <p id="cv-file-help">Choose one PDF, up to 5 MiB.</p>

        <input
          id="candidate-cv"
          name="cv"
          type="file"
          accept=".pdf,application/pdf"
          aria-describedby="cv-file-help"
          disabled={locked || state.kind === 'uploading'}
          onChange={event => {
            setFile(event.target.files?.[0] ?? null)
            setState({ kind: 'idle' })
            onUploadChange(null, false)
          }}
        />

        <button
          type="submit"
          disabled={
            locked || !file || state.kind === 'uploading' || state.kind === 'success'
          }
        >
          {state.kind === 'uploading' ? 'Uploading…' : 'Upload CV'}
        </button>
      </form>

      {state.kind === 'error' && <p role="alert">{state.message}</p>}

      {state.kind === 'success' && (
        <p role="status">CV uploaded. Your application has not been submitted yet.</p>
      )}
    </section>
  )
}