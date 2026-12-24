import { useEffect, useState } from 'react'
import { Activity, BookOpen, FileText, Files, Layers3, ListChecks, MessageSquareText, Sparkles, Upload } from 'lucide-react'
import { Link } from 'react-router-dom'
import { getLibraryStats } from '../api'
import { DocumentList, formatCount } from '../components/Library'
import { useWorkflowPage } from '../workflows'
import { WorkflowRows } from './WorkflowHistory'

function HeroArt() {
  return (
    <div className="hero-art" aria-hidden="true">
      <div className="orbit orbit-outer" />
      <div className="orbit orbit-middle" />
      <div className="orbit orbit-inner" />
      <div className="orbit-center"><FileText size={48} strokeWidth={1.45} /></div>
      <div className="orbit-node orbit-node-top"><Sparkles size={18} /></div>
      <div className="orbit-node orbit-node-right"><MessageSquareText size={18} /></div>
      <div className="orbit-node orbit-node-bottom"><Layers3 size={18} /></div>
      <span className="orbit-dot orbit-dot-first" />
      <span className="orbit-dot orbit-dot-second" />
      <span className="orbit-dot orbit-dot-third" />
    </div>
  )
}

function Metrics({ library }) {
  const { documents, loading, error } = library
  const hasData = documents.length > 0 || (!loading && !error)
  const [stats, setStats] = useState(null)
  const [statsLoading, setStatsLoading] = useState(true)
  const [statsError, setStatsError] = useState(false)

  useEffect(() => {
    if (loading) return
    const controller = new AbortController()
    setStatsLoading(true)
    setStatsError(false)
    getLibraryStats(controller.signal).then((data) => {
      if (!controller.signal.aborted) setStats(data)
    }).catch(() => {
      if (!controller.signal.aborted) { setStats(null); setStatsError(true) }
    }).finally(() => {
      if (!controller.signal.aborted) setStatsLoading(false)
    })
    return () => controller.abort()
  }, [documents, loading])

  const libraryChunks = hasData && documents.every(({ chunk_count }) => Number.isInteger(chunk_count))
    ? documents.reduce((total, item) => total + item.chunk_count, 0) : null
  const metrics = [
    { label: 'Uploaded documents', value: stats?.document_count ?? (hasData ? documents.length : null), icon: BookOpen, color: 'violet' },
    { label: 'Indexed pages', value: stats?.indexed_page_count, icon: FileText, color: 'blue' },
    { label: 'Indexed chunks', value: stats?.indexed_chunk_count ?? libraryChunks, icon: Layers3, color: 'mint' },
  ]

  return (
    <div className="dashboard-stats">
      <dl className="metrics" aria-label="Library overview">
        {metrics.map(({ label, value, icon: Icon, color }) => (
          <div className="metric panel" key={label}>
            <span className={`icon-tile metric-icon ${color}`}><Icon size={21} aria-hidden="true" /></span>
            <div>
              <dt>{label}</dt>
              <dd>{statsLoading && value == null
                ? <span className="skeleton metric-skeleton" aria-label="Loading" /> : formatCount(value)}</dd>
            </div>
          </div>
        ))}
      </dl>
      {statsError && <p className="finding-empty">The backend did not provide an indexed page count.</p>}
    </div>
  )
}

export default function Dashboard({ library, connection, revision }) {
  const { records, loading, error } = useWorkflowPage(5, 0, revision)
  const connectionText = { online: 'Backend connected', checking: 'Checking backend', offline: 'Backend offline' }
  return (
    <div className="page dashboard">
      <div className="page-heading workflow-page-heading">
        <div><h1>Dashboard</h1><p>Manage your PDF library and find answers with source citations.</p></div>
        <span className={`workflow-badge dashboard-connection ${connection === 'online' ? 'completed' : 'neutral'}`}>
          <Activity size={15} aria-hidden="true" /> {connectionText[connection]}
        </span>
      </div>
      <section className="hero" aria-labelledby="hero-title">
        <div className="hero-copy">
          <h2 id="hero-title">Ask your documents</h2>
          <p>Find answers across your library or focus on a single PDF. Open cited passages to read the evidence.</p>
          <Link to="/assistant" className="button hero-button">
            <Sparkles size={17} aria-hidden="true" /> Open AI Assistant
          </Link>
        </div>
        <HeroArt />
      </section>
      <Metrics library={library} />
      <section className="panel recent-workflows" aria-labelledby="recent-workflows-heading">
        <div className="panel-heading"><h2 id="recent-workflows-heading">Recent workflows</h2>
          <Link className="button button-secondary" to="/workflows">View history</Link>
        </div>
        {loading ? <p className="workflow-list-message" role="status">Loading workflow activity…</p>
          : error ? <p className="workflow-list-message report-error" role="alert">{error}</p>
            : records.length ? <WorkflowRows records={records} documents={library.documents} compact />
              : <p className="workflow-list-message">Analysis and comparison activity will appear here.</p>}
      </section>
      <div className="dashboard-lower">
        <section className="panel library-panel" aria-labelledby="recent-heading">
          <div className="panel-heading">
            <h2 id="recent-heading">Recent uploads</h2>
            <Link className="button button-secondary" to="/documents">View library</Link>
          </div>
          <DocumentList library={library} limit={4} showEmptyLink />
        </section>
        <section className="panel actions-panel" aria-labelledby="actions-heading">
          <div className="panel-heading"><h2 id="actions-heading">Quick actions</h2></div>
          <Link to="/documents#upload" className="quick-action">
            <span className="icon-tile violet"><Upload size={18} aria-hidden="true" /></span>
            <span><strong>Upload a PDF</strong><small>Add a document to your library</small></span>
          </Link>
          <Link to="/assistant" className="quick-action">
            <span className="icon-tile blue"><MessageSquareText size={18} aria-hidden="true" /></span>
            <span><strong>Ask a question</strong><small>Search your uploaded documents</small></span>
          </Link>
          <Link to="/analysis" className="quick-action">
            <span className="icon-tile mint"><ListChecks size={18} aria-hidden="true" /></span>
            <span><strong>Analyze a document</strong><small>Extract terms with citations</small></span>
          </Link>
          <Link to="/comparison" className="quick-action">
            <span className="icon-tile violet"><Files size={18} aria-hidden="true" /></span>
            <span><strong>Compare documents</strong><small>Review differences side by side</small></span>
          </Link>
        </section>
      </div>
    </div>
  )
}
