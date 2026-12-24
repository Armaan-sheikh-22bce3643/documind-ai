import { useState } from 'react'
import { ArrowLeft, ArrowRight, ChevronRight, History, LoaderCircle, RefreshCw } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { StatusBadge, WorkflowResult } from '../components/WorkflowResult'
import { formatDate, formatDuration, statusLabels, useHistoricalWorkflow, useWorkflowPage, workflowDocuments, workflowTypeLabels } from '../workflows'

const PAGE_SIZE = 10

export function WorkflowRows({ records, documents, compact = false }) {
  return (
    <ul className={`workflow-rows ${compact ? 'compact' : ''}`}>
      {records.map((record) => {
        const names = workflowDocuments(record, documents)
        return (
          <li key={record.workflow_id}>
            <Link className="workflow-row" to={`/workflows/${record.workflow_id}`}>
              <div className="history-workflow-name">
                <strong>{workflowTypeLabels[record.workflow_type]}</strong>
                <span>{names.join(' → ')}</span>
              </div>
              <StatusBadge status={record.status} />
              <div className="history-meta">
                <time dateTime={record.created_at}>{formatDate(record.created_at)}</time>
                {!compact && (
                  <span>{formatDuration(record.duration_ms)}
                    {record.result && ` · ${record.result.findings.length} findings`}
                  </span>
                )}
              </div>
              <ChevronRight className="history-chevron" size={18} aria-hidden="true" />
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

export function WorkflowHistory({ library, revision }) {
  const [offset, setOffset] = useState(0)
  const [type, setType] = useState('')
  const [status, setStatus] = useState('')
  const { records, loading, error, refresh } = useWorkflowPage(PAGE_SIZE + 1, offset, revision)
  const page = records.slice(0, PAGE_SIZE)
  const filtered = page.filter((record) => (!type || record.workflow_type === type) && (!status || record.status === status))

  return (
    <div className="page intelligence-page">
      <div className="page-heading workflow-page-heading">
        <div><h1>Workflow History</h1><p>Reopen saved results and download reports.</p></div>
        <button type="button" className="button button-secondary" disabled={loading} onClick={refresh}>
          <RefreshCw size={16} aria-hidden="true" /> Refresh history
        </button>
      </div>
      <section className="panel history-panel" aria-label="Saved workflows">
        <div className="history-filters">
          <div>
            <label htmlFor="workflow-type-filter">Workflow type</label>
            <select id="workflow-type-filter" value={type} onChange={(event) => setType(event.target.value)}>
              <option value="">All types</option>
              {Object.entries(workflowTypeLabels).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="workflow-status-filter">Status</label>
            <select id="workflow-status-filter" value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">All statuses</option>
              {Object.entries(statusLabels).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
            </select>
          </div>
          <p>Filters apply to the current page.</p>
        </div>
        {loading ? <p className="workflow-list-message" role="status"><LoaderCircle size={18} className="spinner" /> Loading workflows…</p>
          : error ? <p className="workflow-list-message report-error" role="alert">{error}</p>
            : filtered.length ? <WorkflowRows records={filtered} documents={library.documents} />
              : (
                <div className="empty-state">
                  <span className="icon-tile empty-icon"><History size={22} aria-hidden="true" /></span>
                  <h2>{page.length ? 'No matches on this page' : offset ? 'No workflows on this page' : 'No workflows yet'}</h2>
                  <p>{page.length ? 'Change the filters or browse another page.' : offset
                    ? 'Return to the previous page to see saved workflows.' : 'Run an analysis or comparison to save your first result.'}</p>
                  {!offset && !page.length && <Link className="button button-secondary" to="/analysis">Open Document Analysis</Link>}
                </div>
              )}
        <div className="history-pagination" aria-label="Workflow history pagination">
          <span>Page {offset / PAGE_SIZE + 1}{!loading && (type || status) ? ` · ${filtered.length} of ${page.length} shown` : ''}</span>
          <div>
            <button className="button button-secondary" type="button" disabled={loading || offset === 0}
              onClick={() => setOffset(offset - PAGE_SIZE)}><ArrowLeft size={15} aria-hidden="true" /> Previous</button>
            <button className="button button-secondary" type="button" disabled={loading || records.length <= PAGE_SIZE}
              onClick={() => setOffset(offset + PAGE_SIZE)}>Next <ArrowRight size={15} aria-hidden="true" /></button>
          </div>
        </div>
      </section>
    </div>
  )
}

export function HistoricalWorkflow() {
  const { workflowId } = useParams()
  const { loading, record, error, refresh } = useHistoricalWorkflow(workflowId)
  return (
    <div className="page intelligence-page">
      <Link className="workflow-link history-back" to="/workflows"><ArrowLeft size={16} aria-hidden="true" /> Workflow History</Link>
      <div className="page-heading workflow-page-heading">
        <div><h1>Saved workflow</h1>{record && <p className="saved-id">{record.workflow_id}</p>}</div>
        <button type="button" className="button button-secondary" disabled={loading} onClick={refresh}>
          <RefreshCw size={16} aria-hidden="true" /> Refresh result
        </button>
      </div>
      {loading && <p className="workflow-list-message" role="status"><LoaderCircle size={18} className="spinner" /> Loading saved workflow…</p>}
      {error && <div className="notice notice-error" role="alert">{error}</div>}
      {record && <WorkflowResult key={record.workflow_id} record={record} historical />}
    </div>
  )
}
