import { useRef, useState } from 'react'
import { AlertCircle, ChevronDown, Clock3, Download, FileText, LoaderCircle } from 'lucide-react'
import { Link } from 'react-router-dom'
import { downloadWorkflow, errorMessage } from '../api'
import { formatDate, formatDuration, operations, statusLabels, workflowTypeLabels } from '../workflows'

const comparisonSections = [
  ['added', 'Additions'], ['removed', 'Removals'], ['changed', 'Modified values and wording'],
  ['possible_contradiction', 'Possible contradictions'], ['unmatched', 'Unmatched clauses'],
]

const analysisFields = [
  ['responsible_party', 'Responsible party'], ['required_action', 'Required action'], ['deliverable', 'Deliverable'],
  ['conditions', 'Conditions'], ['dependency', 'Dependency'], ['completion_requirement', 'Completion requirement'],
  ['deadline_text', 'Deadline wording'], ['calendar_date', 'Calendar date'], ['reference_text', 'Reference wording'],
  ['amount_text', 'Financial value'],
]

export function StatusBadge({ status }) {
  return <span className={`workflow-badge ${status}`}>{statusLabels[status] || status}</span>
}

function Verification({ status }) {
  return status === 'verified'
    ? <span className="workflow-badge completed">Verified evidence</span>
    : <span className="workflow-badge partial">Needs human review</span>
}

function ReportDownloads({ record }) {
  const [active, setActive] = useState('')
  const [error, setError] = useState('')
  const busy = useRef(false)

  async function download(format) {
    if (busy.current) return
    busy.current = true
    setActive(format)
    setError('')
    try {
      await downloadWorkflow(record.workflow_id, format)
    } catch (failure) {
      setError(errorMessage(failure, 'Could not download this report.'))
    } finally {
      busy.current = false
      setActive('')
    }
  }

  return (
    <div className="report-downloads">
      <div className="report-buttons" role="group" aria-label="Download report">
        {['pdf', 'csv', 'json'].map((format) => (
          <button key={format} type="button" className="button button-secondary" disabled={Boolean(active)}
            aria-label={`Download ${format.toUpperCase()} report`} onClick={() => download(format)}>
            {active === format ? <LoaderCircle size={15} className="spinner" aria-hidden="true" />
              : <Download size={15} aria-hidden="true" />}
            {format.toUpperCase()}
          </button>
        ))}
      </div>
      {active && <span className="sr-only" role="status">Downloading {active.toUpperCase()} report</span>}
      {error && <p role="alert" className="report-error">{error}</p>}
    </div>
  )
}

function Citations({ evidence }) {
  return (
    <div className="sources">
      {evidence.map(({ chunk_id, page_number, filename, quote }, index) => (
        <details key={`${chunk_id}-${index}`} className="source-card workflow-source">
          <summary>
            <FileText size={15} aria-hidden="true" />
            <strong>{filename}</strong>
            <span className="source-page">Page {page_number}</span>
            <ChevronDown size={16} className="source-chevron" aria-hidden="true" />
          </summary>
          <blockquote>{quote}</blockquote>
        </details>
      ))}
    </div>
  )
}

function Coverage({ coverage, label }) {
  const { document, inspected_chunks, inspected_pages, complete } = coverage
  const partial = !complete || inspected_pages.length < document.page_count
  return (
    <div className="coverage-card">
      <div className="coverage-top"><strong>{label}</strong><span className={`workflow-badge ${partial ? 'partial' : 'neutral'}`}>
        {partial ? 'Limited coverage' : 'Complete indexed coverage'}
      </span></div>
      <p className="workflow-filename">{document.filename}</p>
      <dl className="coverage-meta">
        <div><dt>Pages inspected</dt><dd>{inspected_pages.length} of {document.page_count}</dd></div>
        <div><dt>Chunks inspected</dt><dd>{inspected_chunks} of {document.chunk_count}</dd></div>
      </dl>
      {inspected_pages.length > 0 && <p className="coverage-pages">Source pages {inspected_pages.join(', ')}</p>}
    </div>
  )
}

function AnalysisFindings({ result, selected }) {
  return operations.filter(([id]) => selected.includes(id)).map(([id, label]) => {
    const findings = result.findings.filter((finding) => finding.operation === id)
    return (
      <section className="finding-section" key={id}>
        <div className="finding-section-heading"><h3>{label}</h3><span className="count-badge">{findings.length}</span></div>
        {findings.length ? findings.map((finding, index) => (
          <article className="panel finding-card" key={index}>
            <div className="finding-title">
              <h4>{finding.title}</h4>
              <Verification status={finding.verification_status} />
            </div>
            {finding.basis && <p className="risk-basis">{finding.basis === 'stated_term' ? 'Directly stated term' : 'Interpretation'}</p>}
            <p className="finding-copy">{finding.description}</p>
            <dl className="finding-meta">
              {analysisFields.filter(([key]) => finding[key] != null).map(([key, name]) => (
                <div key={key}><dt>{name}</dt><dd>{finding[key]}</dd></div>
              ))}
            </dl>
            <Citations evidence={finding.evidence} />
          </article>
        )) : <p className="finding-empty">No findings recorded for this operation.</p>}
      </section>
    )
  })
}

function EvidenceSide({ side, name, passage, citations }) {
  return (
    <section className="evidence-side">
      <h5>Document {side}</h5>
      <p className="workflow-filename">{name}</p>
      {passage ? <p className="finding-copy">{passage}</p> : <p className="finding-empty">No corresponding passage recorded.</p>}
      {citations.length > 0 && <Citations evidence={citations} />}
    </section>
  )
}

function ComparisonFindings({ result }) {
  return comparisonSections.map(([id, label]) => {
    const findings = result.findings.filter((finding) => finding.finding_type === id)
    if (!findings.length) return null
    return (
      <section className="finding-section" key={id}>
        <div className="finding-section-heading"><h3>{label}</h3><span className="count-badge">{findings.length}</span></div>
        {findings.map((finding, index) => (
          <article className="panel finding-card" key={index}>
            <div className="finding-title"><h4>{finding.topic}</h4><Verification status={finding.verification_status} /></div>
            <p className="finding-copy">{finding.explanation}</p>
            <div className="comparison-evidence">
              <EvidenceSide side="A" name={result.document_a.document.filename}
                passage={finding.document_a_passage} citations={finding.document_a_citations} />
              <EvidenceSide side="B" name={result.document_b.document.filename}
                passage={finding.document_b_passage} citations={finding.document_b_citations} />
            </div>
          </article>
        ))}
      </section>
    )
  })
}

export function WorkflowResult({ record, historical = false }) {
  const { result, status } = record
  const analysis = record.workflow_type === 'analyze'
  const coverage = result && (analysis ? [result.coverage] : [result.document_a, result.document_b])
  const partial = status === 'partial' || result?.partial || coverage?.some(
    (item) => !item.complete || item.inspected_pages.length < item.document.page_count,
  )
  const verified = result?.findings.filter((finding) => finding.verification_status === 'verified').length
  const exportable = result && ['completed', 'partial'].includes(status)

  return (
    <section className="workflow-result" aria-label="Workflow results">
      <div className="panel result-overview">
        <div className="result-header">
          <div>
            <div className="finding-title">
              <h2>{workflowTypeLabels[record.workflow_type]} results</h2><StatusBadge status={status} />
            </div>
            <div className="result-duration">
              <Clock3 size={15} aria-hidden="true" />
              {formatDate(record.created_at)} · Processing time {formatDuration(record.duration_ms)}
            </div>
            {!historical && <Link className="workflow-link" to={`/workflows/${record.workflow_id}`}>Open saved result</Link>}
          </div>
          {exportable && <ReportDownloads record={record} />}
        </div>
        {result && (
          <dl className="results-counts">
            <div><dt>Total findings</dt><dd>{result.findings.length}</dd></div>
            <div><dt>Verified findings</dt><dd>{verified}</dd></div>
            <div><dt>Needs human review</dt><dd>{result.findings.length - verified}</dd></div>
          </dl>
        )}
      </div>
      {record.error && <div className="notice notice-error" role="alert"><AlertCircle size={19} /><p>{record.error.message}</p></div>}
      {!result && !record.error && <p className="finding-empty">No results have been saved for this workflow yet.</p>}
      {result && (
        <>
          {(partial || result.limitations.length > 0) && (
            <div className="notice workflow-warning">
              <AlertCircle size={19} aria-hidden="true" />
              <div>
                <strong>{partial ? 'Partial results or limited document coverage' : 'Workflow limitations'}</strong>
                {partial && <p>Review the findings in the context of the pages and chunks inspected.</p>}
                {result.limitations.length > 0 && (
                  <ul>{result.limitations.map((limitation, index) => <li key={index}>{limitation}</li>)}</ul>
                )}
              </div>
            </div>
          )}
          <div className={`coverage-grid ${analysis ? '' : 'two-documents'}`}>
            {coverage.map((item, index) => (
              <Coverage key={item.document.document_id} coverage={item} label={analysis ? 'Source document' : `Document ${index === 0 ? 'A' : 'B'}`} />
            ))}
          </div>
          <p className="result-evidence-note">Verification checks the cited text. Review interpretations against the full document.</p>
          {analysis ? <AnalysisFindings result={result} selected={record.operations} />
            : result.findings.length ? <ComparisonFindings result={result} />
              : <p className="finding-empty">This comparison recorded no findings.</p>}
        </>
      )}
    </section>
  )
}
