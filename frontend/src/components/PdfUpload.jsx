import { useEffect, useRef, useState } from 'react'
import { CircleAlert, FileUp, LoaderCircle, Upload } from 'lucide-react'
import { useLocation } from 'react-router-dom'
import { errorMessage, maxPdfBytes, uploadDocument } from '../api'

const sizeLimit = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(maxPdfBytes / 1024 ** 2)

async function validatePdf(file) {
  if (!file.size) throw new Error('The selected file is empty.')
  if (file.size > maxPdfBytes) throw new Error(`Choose a PDF no larger than ${sizeLimit} MiB.`)
  const signature = await file.slice(0, 1024).text()
  if (!signature.includes('%PDF-')) throw new Error('Choose a valid PDF file.')
}

export default function PdfUpload({ onUploaded, notify }) {
  const input = useRef(null)
  const browse = useRef(null)
  const busy = useRef(false)
  const dragDepth = useRef(0)
  const [dragging, setDragging] = useState(false)
  const [upload, setUpload] = useState(null)
  const [error, setError] = useState('')
  const location = useLocation()

  useEffect(() => {
    if (location.hash === '#upload') browse.current?.focus()
  }, [location.hash, location.key])

  async function handleFiles(files) {
    if (!files.length || busy.current) return
    setError('')
    if (files.length !== 1) {
      setError('Upload one PDF at a time.')
      return
    }

    const [file] = files
    busy.current = true
    setUpload({ name: file.name, stage: 'Checking PDF', percent: null })
    try {
      await validatePdf(file)
    } catch (failure) {
      setError(failure.message)
      setUpload(null)
      busy.current = false
      return
    }
    setUpload({ name: file.name, stage: 'Uploading PDF', percent: null })

    try {
      const result = await uploadDocument(file, ({ loaded, total }) => {
        const percent = total ? Math.min(100, Math.floor(loaded / total * 100)) : null
        setUpload({
          name: file.name,
          percent,
          stage: percent === 100 ? 'Processing PDF' : 'Uploading PDF',
        })
      })
      notify('Document uploaded', result.filename)
      onUploaded()
    } catch (failure) {
      setError(errorMessage(failure, 'Could not upload this PDF. Check the file and try again.'))
    } finally {
      setUpload(null)
      busy.current = false
    }
  }

  function onDragEnter(event) {
    event.preventDefault()
    if (!event.dataTransfer.types.includes('Files')) return
    dragDepth.current += 1
    setDragging(true)
  }

  function onDragLeave(event) {
    event.preventDefault()
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (!dragDepth.current) setDragging(false)
  }

  return (
    <section id="upload" className="panel upload-panel" aria-labelledby="upload-heading">
      <div className="panel-heading"><h2 id="upload-heading">Upload a document</h2></div>
      <div
        className={`drop-zone${dragging ? ' is-dragging' : ''}`}
        onDragEnter={onDragEnter}
        onDragLeave={onDragLeave}
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault()
          dragDepth.current = 0
          setDragging(false)
          handleFiles(Array.from(event.dataTransfer.files))
        }}
      >
        <span className="icon-tile drop-icon"><FileUp size={26} aria-hidden="true" /></span>
        <h3>Drag and drop your PDF</h3>
        <p>One PDF at a time, up to {sizeLimit} MiB.</p>
        <input
          ref={input}
          aria-label="PDF file"
          type="file"
          accept=".pdf,application/pdf"
          hidden
          disabled={Boolean(upload)}
          onChange={(event) => {
            const files = Array.from(event.target.files)
            event.target.value = ''
            handleFiles(files)
          }}
        />
        <button ref={browse} className="button button-primary" type="button" disabled={Boolean(upload)} onClick={() => input.current.click()}>
          <Upload size={16} aria-hidden="true" /> Browse files
        </button>
      </div>
      {upload && (
        <div className="upload-progress" role="status">
          <LoaderCircle size={20} className="spinner" aria-hidden="true" />
          <div className="upload-progress-copy">
            <strong>{upload.stage}</strong>
            <p>{upload.name}</p>
            {upload.percent === 100
              ? <p>Extracting text and generating embeddings.</p>
              : <progress aria-label="PDF upload progress" max="100" value={upload.percent ?? undefined} />}
          </div>
          {upload.percent !== null && <span>{upload.percent}%</span>}
        </div>
      )}
      {error && <div className="notice notice-error" role="alert"><CircleAlert size={19} aria-hidden="true" /><p>{error}</p></div>}
    </section>
  )
}
