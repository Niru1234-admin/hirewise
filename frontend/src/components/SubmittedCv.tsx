import { useEffect, useRef, useState } from 'react'
import { Button } from './base/buttons/button'

type SubmittedCvProps = {
  path: string
  accessToken: string
}

export default function SubmittedCv({ path, accessToken }: SubmittedCvProps) {
  const [pdfUrl, setPdfUrl] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const pendingRequest = useRef<AbortController | null>(null)
  const objectUrl = useRef('')

  useEffect(() => {
    return () => {
      pendingRequest.current?.abort()
      if (objectUrl.current) URL.revokeObjectURL(objectUrl.current)
    }
  }, [])

  async function openCv() {
    if (pendingRequest.current) return

    const controller = new AbortController()
    pendingRequest.current = controller
    setLoading(true)
    setError('')

    try {
      const response = await fetch(path, {
        headers: { Authorization: `Bearer ${accessToken}` },
        cache: 'no-store',
        signal: controller.signal,
      })

      if (response.status === 404) {
        setError('No submitted CV is available for this application.')
        return
      }

      if (response.status === 401 || response.status === 403) {
        setError('Your account could not open this CV. Check your sign-in and access.')
        return
      }

      if (!response.ok || !response.headers.get('content-type')?.startsWith('application/pdf')) {
        throw new Error('CV response was unavailable.')
      }

      const pdf = await response.blob()
      if (controller.signal.aborted) return

      objectUrl.current = URL.createObjectURL(pdf)
      setPdfUrl(objectUrl.current)
    } catch {
      if (!controller.signal.aborted) {
        setError('Could not load the submitted CV. Please try again.')
      }
    } finally {
      pendingRequest.current = null
      if (!controller.signal.aborted) setLoading(false)
    }
  }

  return (
    <section className="space-y-3 border-t pt-4" aria-label="Submitted CV">
      {pdfUrl ? (
        <>
          <iframe
            src={pdfUrl}
            title="Submitted candidate CV"
            className="h-[32rem] w-full rounded-md border"
          />
          <a className="underline" href={pdfUrl} download="submitted-cv.pdf">
            Download PDF
          </a>
        </>
      ) : (
        <Button className="staff-auth__primary" onPress={openCv} isDisabled={loading}>
          {loading ? 'Loading CV…' : 'View submitted CV'}
        </Button>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  )
}
