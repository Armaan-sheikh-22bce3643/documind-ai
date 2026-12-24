import { useEffect, useId, useState } from 'react'
import { ArrowLeftRight, ArrowRight, BookOpen, ChevronDown, Files, ListChecks, LoaderCircle } from 'lucide-react'
import { Link } from 'react-router-dom'
import { LibraryError, formatCount } from '../components/Library'
import { WorkflowResult } from '../components/WorkflowResult'
import { formatDate, formatDuration, operations, workflowTypeLabels } from '../workflows'

function DocumentPicker({ label, documents, id, onChange, disabled }) {
  const name = useId()
  const document = documents.find(({ document_id }) => document_id === id)
  return (
    <div className="workflow-picker">
      <label htmlFor={name}>{label}</label>
      <div className="select-wrap workflow-select">
        <select id={name} value={id} onChange={(event) => onChange(event.target.value)} disabled={disabled} required>
          <option value="">Choose a PDF</option>
          {documents.map(({ document_id, filename }) => (
            <option key={document_id} value={document_id}>{filename}</option>
          ))}
        </select>
        <ChevronDown size={17} aria-hidden="true" />
      </div>
      {document && (
        <dl className="document-selection-meta">
          <div><dt>PDF pages</dt><dd>{formatCount(document.page_count)}</dd></div>
          <div><dt>Indexed chunks</dt><dd>{formatCount(document.chunk_count)}</dd></div>
          <div><dt>Uploaded</dt><dd>{formatDate(document.created_at)}</dd></div>
        </dl>
      )}
    </div>
  )
}

function LibraryState({ library }) {
  if (library.error) return <LibraryError error={library.error} onRetry={library.refresh} />
  if (library.loading && !library.documents.length) return <p role="status">Loading your document library…</p>
  if (library.documents.length) return null
  return (
    <div className="notice workflow-info">
      <BookOpen size={19} aria-hidden="true" />
      <div><strong>Your library is empty</strong><p>Upload a PDF to start a workflow.</p></div>
      <Link className="button button-secondary" to="/documents#upload">Upload a PDF</Link>
    </div>
  )
}

function RunProgress({ active }) {
  const [elapsed, setElapsed] = useState(() => Date.now() - active.started)
  useEffect(() => {
    const timer = window.setInterval(() => setElapsed(Date.now() - active.started), 500)
    return () => window.clearInterval(timer)
  }, [active])
  return (
    <div className="notice workflow-info execution-progress" role="status">
      <LoaderCircle size={20} className="spinner" aria-hidden="true" />
      <div>
        <strong>{workflowTypeLabels[active.type]} in progress</strong>
        <p>Local AI may take up to about two minutes. Saved results will appear in Workflow History.</p>
      </div>
      <span className="elapsed" aria-label="Elapsed execution time" aria-live="off">
        {elapsed < 1000 ? '0 s' : formatDuration(elapsed)} elapsed
      </span>
    </div>
  )
}

function WorkflowOutcome({ execution, type }) {
  const run = execution.runs[type]
  if (execution.active) return <RunProgress key={execution.active.started} active={execution.active} />
  if (run?.record) return <WorkflowResult key={run.record.workflow_id} record={run.record} />
  if (!run?.error) return null
  return (
    <div className="notice notice-error" role="alert">
      <div><strong>Couldn’t start or retrieve the workflow</strong><p>{run.error}</p></div>
      <Link className="button button-secondary" to="/workflows">Workflow History</Link>
    </div>
  )
}

export function Analysis({ library, execution }) {
  const [documentId, setDocumentId] = useState('')
  const [selected, setSelected] = useState([])
  const documentPresent = library.documents.some(({ document_id }) => document_id === documentId)
  const canRun = documentPresent && selected.length > 0 && !execution.active && !library.error

  function submit(event) {
    event.preventDefault()
    if (canRun) {
      execution.submit('analyze', {
        document_id: documentId, operations: operations.map(([id]) => id).filter((id) => selected.includes(id)),
      })
    }
  }

  return (
    <div className="page intelligence-page">
      <div className="page-heading">
        <h1>Document Analysis</h1>
        <p>Extract terms, responsibilities, and risks from a PDF with page-level evidence.</p>
      </div>
      <LibraryState library={library} />
      <form className="panel workflow-form" onSubmit={submit} aria-label="Configure document analysis">
        <div className="workflow-setup">
          <section className="workflow-document-panel">
            <div className="workflow-section-title"><BookOpen size={19} aria-hidden="true" /><h2>Source document</h2></div>
            <DocumentPicker label="Document" documents={library.documents} id={documentId} onChange={setDocumentId}
              disabled={Boolean(execution.active || library.loading || library.error || !library.documents.length)} />
          </section>
          <fieldset className="workflow-operations" disabled={Boolean(execution.active)}>
            <legend>Analysis operations</legend>
            <div className="operation-tools">
              <span>{selected.length} of {operations.length} selected</span>
              <div>
                <button type="button" className="workflow-text-button" disabled={selected.length === operations.length}
                  onClick={() => setSelected(operations.map(([id]) => id))}>Select all</button>
                <button type="button" className="workflow-text-button" disabled={!selected.length}
                  onClick={() => setSelected([])}>Deselect all</button>
              </div>
            </div>
            <div className="operation-grid">
              {operations.map(([id, label, hint]) => (
                <label className="operation-choice" key={id}>
                  <input type="checkbox" checked={selected.includes(id)} onChange={({ currentTarget }) => {
                    const checked = currentTarget.checked
                    setSelected((items) => checked ? [...items, id] : items.filter((item) => item !== id))
                  }} />
                  <span><strong>{label}</strong><small>{hint}</small></span>
                </label>
              ))}
            </div>
          </fieldset>
        </div>
        <div className="workflow-form-footer">
          <p>Choose a PDF and at least one operation.</p>
          <button className="button button-primary" type="submit" disabled={!canRun}>
            <ListChecks size={17} aria-hidden="true" /> Run Analysis
          </button>
        </div>
      </form>
      <WorkflowOutcome type="analyze" execution={execution} />
    </div>
  )
}

export function Comparison({ library, execution }) {
  const [a, setA] = useState('')
  const [b, setB] = useState('')
  const duplicate = Boolean(a && a === b)
  const validIds = [a, b].every((id) => library.documents.some(({ document_id }) => document_id === id))
  const canRun = validIds && !duplicate && !execution.active && !library.error
  const disabled = Boolean(execution.active || library.loading || library.error || !library.documents.length)

  function submit(event) {
    event.preventDefault()
    if (canRun) execution.submit('compare', { document_a_id: a, document_b_id: b })
  }

  return (
    <div className="page intelligence-page">
      <div className="page-heading">
        <h1>Document Comparison</h1>
        <p>Review additions, removals, and differences with evidence from both documents.</p>
      </div>
      <LibraryState library={library} />
      <form className="panel workflow-form" onSubmit={submit} aria-label="Configure document comparison">
        <div className="comparison-direction">
          <span>Document A <ArrowRight size={14} aria-label="to" /> Document B</span>
          <p>Added and removed findings are relative to this order.</p>
        </div>
        <div className="comparison-pickers">
          <DocumentPicker label="Document A" documents={library.documents} id={a} onChange={setA} disabled={disabled} />
          <button className="button button-secondary swap-documents" type="button" disabled={disabled || (!a && !b)}
            onClick={() => { setA(b); setB(a) }}><ArrowLeftRight size={17} aria-hidden="true" /> Swap</button>
          <DocumentPicker label="Document B" documents={library.documents} id={b} onChange={setB} disabled={disabled} />
        </div>
        {duplicate && <p role="alert" className="comparison-validation">Choose two different PDFs to compare.</p>}
        <div className="workflow-form-footer">
          <p>Choose two PDFs from your library.</p>
          <button className="button button-primary" type="submit" disabled={!canRun}>
            <Files size={17} aria-hidden="true" /> Compare Documents
          </button>
        </div>
      </form>
      <WorkflowOutcome type="compare" execution={execution} />
    </div>
  )
}
