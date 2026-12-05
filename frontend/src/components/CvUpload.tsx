import { useRef } from 'react'

type CvUploadProps = {
  file: File | null
  onFileChange: (file: File | null) => void
}

export default function CvUpload({ file, onFileChange }: CvUploadProps) {
  const input = useRef<HTMLInputElement>(null)

  return (
    <div className="cv-upload">
      <label htmlFor="candidate-cv">CV file</label>
      <p id="cv-file-help">Choose one PDF, up to 5 MiB.</p>

      <input
        ref={input}
        id="candidate-cv"
        name="cv"
        type="file"
        accept=".pdf,application/pdf"
        aria-describedby="cv-file-help"
        required
        onChange={event => onFileChange(event.target.files?.[0] ?? null)}
      />

      {file && (
        <button
          type="button"
          onClick={() => {
            if (input.current) input.current.value = ''
            onFileChange(null)
            input.current?.focus()
          }}
        >
          Remove CV
        </button>
      )}
    </div>
  )
}
