import { DocumentList } from '../components/Library'
import PdfUpload from '../components/PdfUpload'

export default function Documents({ library, notify }) {
  return (
    <div className="page">
      <div className="page-heading">
        <h1>Documents</h1>
        <p>Upload PDFs and choose which documents to ask about.</p>
      </div>
      <PdfUpload onUploaded={library.refresh} notify={notify} />
      <section className="panel library-panel" aria-labelledby="library-heading">
        <div className="panel-heading">
          <h2 id="library-heading">Document library</h2>
          {(!library.loading || library.documents.length > 0) && !library.error && (
            <span className="count-badge">{library.documents.length} {library.documents.length === 1 ? 'PDF' : 'PDFs'}</span>
          )}
        </div>
        <DocumentList library={library} />
      </section>
    </div>
  )
}
