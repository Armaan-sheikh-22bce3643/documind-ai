import { AlertCircle, BookOpen, FileText, RefreshCw, Sparkles } from 'lucide-react'
import { Link } from 'react-router-dom'

const uploadDate = new Intl.DateTimeFormat(undefined, {
  month: 'short', day: 'numeric', year: 'numeric',
})

export function formatCount(value) {
  return Number.isInteger(value) ? value.toLocaleString() : '—'
}

export function LibraryError({ error, onRetry }) {
  return (
    <div className="notice notice-error" role="alert">
      <AlertCircle size={19} aria-hidden="true" />
      <div><strong>Couldn’t refresh the library</strong><p>{error}</p></div>
      <button className="button button-secondary" type="button" onClick={onRetry}>
        <RefreshCw size={15} aria-hidden="true" /> Retry
      </button>
    </div>
  )
}

export function DocumentList({ library, limit, showEmptyLink = false }) {
  const { documents, loading, error, refresh } = library
  const visible = limit ? documents.slice(0, limit) : documents

  return (
    <>
      {error && <LibraryError error={error} onRetry={refresh} />}
      {loading && !documents.length ? (
        <div className="table-skeleton" role="status" aria-label="Loading documents">
          {[0, 1, 2].map((row) => <span className="skeleton" key={row} />)}
        </div>
      ) : visible.length ? (
        <table className="document-table">
          <thead><tr><th scope="col">Document</th><th scope="col">Pages</th><th scope="col">Chunks</th><th scope="col">Uploaded</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>
            {visible.map((document) => (
              <tr key={document.document_id}>
                <td>
                  <div className="file-cell">
                    <span className="icon-tile file-icon"><FileText size={17} aria-hidden="true" /></span>
                    <span className="file-name">{document.filename}</span>
                  </div>
                </td>
                <td className="table-count"><span className="mobile-cell-label">Pages </span>{formatCount(document.page_count)}</td>
                <td className="table-count"><span className="mobile-cell-label">Chunks </span>{formatCount(document.chunk_count)}</td>
                <td className="table-date"><time dateTime={document.created_at}>{uploadDate.format(new Date(document.created_at))}</time></td>
                <td className="table-action">
                  <Link
                    to={`/assistant?document=${encodeURIComponent(document.document_id)}`}
                    className="button button-quiet"
                    aria-label={`Ask about ${document.filename}`}
                  >
                    <Sparkles size={15} aria-hidden="true" /> Ask AI
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : !error && (
        <div className="empty-state">
          <span className="icon-tile empty-icon"><BookOpen size={22} aria-hidden="true" /></span>
          <h3>No documents yet</h3>
          <p>Upload a PDF to start building your library.</p>
          {showEmptyLink && <Link className="button button-secondary" to="/documents#upload">Upload a PDF</Link>}
        </div>
      )}
    </>
  )
}
