import { useEffect, useState } from 'react'

type Preview = { url: string; page: number; attempt: number } | { error: true; page: number; attempt: number }

export default function CvUploadPreview({ path, pageCount, accessToken, onClose }: {
  path: string
  pageCount: number
  accessToken: string
  onClose: () => void
}) {
  const [page, setPage] = useState(1)
  const [attempt, setAttempt] = useState(0)
  const [preview, setPreview] = useState<Preview>()
  const current = preview?.page === page && preview.attempt === attempt ? preview : undefined

  useEffect(() => {
    const controller = new AbortController()
    let url: string | undefined
    async function load() {
      try {
        const response = await fetch(path + '/preview/' + page, {
          headers: { Authorization: 'Bearer ' + accessToken },
          cache: 'no-store',
          signal: controller.signal,
        })
        if (!response.ok || response.headers.get('Content-Type') !== 'image/png') {
          throw new Error('Preview unavailable')
        }
        const image = await response.blob()
        if (!controller.signal.aborted) {
          url = URL.createObjectURL(image)
          setPreview({ url, page, attempt })
        }
      } catch {
        if (!controller.signal.aborted) setPreview({ error: true, page, attempt })
      }
    }
    void load()
    return () => {
      controller.abort()
      if (url) URL.revokeObjectURL(url)
    }
  }, [accessToken, attempt, page, path])

  return (
    <section className="candidate-page__form-section candidate-page__stack" aria-label="Selected CV preview">
      <div className="candidate-page__actions">
        <button type="button" className="candidate-page__button" onClick={() => setPage(page - 1)}
          disabled={page === 1}>Previous page</button>
        <span aria-live="polite">Page {page} of {pageCount}</span>
        <button type="button" className="candidate-page__button" onClick={() => setPage(page + 1)}
          disabled={page === pageCount}>Next page</button>
        <button type="button" className="candidate-page__text-link" onClick={onClose}>Close preview</button>
      </div>
      {!current && <p role="status">Loading CV preview...</p>}
      {current && 'error' in current && (
        <div className="candidate-page__actions">
          <p role="alert">Could not preview this CV page.</p>
          <button type="button" className="candidate-page__button" onClick={() => setAttempt(attempt + 1)}>Retry preview</button>
        </div>
      )}
      {current && 'url' in current && <img className="candidate-page__cv-preview" src={current.url}
        alt={'Selected CV page ' + page} />}
    </section>
  )
}
