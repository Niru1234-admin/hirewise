import { useRef } from 'react'
import { CandidatePortalIcon } from './CandidatePortalLayout'

type CvUploadProps = {
  file: File | null
  onFileChange: (file: File | null) => void
  error?: string
}

export default function CvUpload({ file, onFileChange, error }: CvUploadProps) {
  const input = useRef<HTMLInputElement>(null)
  const choose = useRef<HTMLButtonElement>(null)

  return (
    <div className="candidate-page__upload">
      <strong id="candidate-cv-label">Résumé/CV *</strong>
      <input ref={input} id="candidate-cv" name="cv" type="file" accept=".pdf,application/pdf" hidden
        aria-labelledby="candidate-cv-label"
        onChange={event => {
          if (event.target.files?.[0]) onFileChange(event.target.files[0])
          event.target.value = ''
        }} />
      <div className={'candidate-page__drop ' + (file ? 'candidate-page__drop--attached' : '')}
        onDragOver={event => event.preventDefault()}
        onDrop={event => {
          event.preventDefault()
          if (event.dataTransfer.files[0]) onFileChange(event.dataTransfer.files[0])
        }}>
        {file ? <div className="candidate-page__icon-text">
          <CandidatePortalIcon name="file" />
          <div><strong>{file.name}</strong><p>{error ? 'Choose a valid replacement' : 'PDF attached'}</p></div>
        </div> : <>
          <span className="candidate-page__upload-icon"><CandidatePortalIcon name="upload" /></span>
          <strong>Choose a file to upload your résumé</strong>
          <p id="cv-file-help">Choose one PDF, up to 5 MiB.</p>
        </>}
        <button ref={choose} type="button" className="candidate-page__button"
          aria-describedby={file ? undefined : 'cv-file-help'} onClick={() => input.current?.click()}>
          {file ? 'Replace file' : 'Choose PDF'}
        </button>
        {file && <button type="button" className="candidate-page__text-link" onClick={() => {
          onFileChange(null)
          choose.current?.focus()
        }}>Remove CV</button>}
      </div>
      {error && <p role="alert" className="candidate-page__error">{error}</p>}
    </div>
  )
}
