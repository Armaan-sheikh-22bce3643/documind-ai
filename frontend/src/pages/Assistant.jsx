import { useEffect, useRef, useState } from 'react'
import { BookOpen, ChevronDown, LoaderCircle, MessageSquarePlus, SendHorizontal, Sparkles } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import ChatMessage from '../components/ChatMessage'
import { LibraryError } from '../components/Library'

const suggestedQuestions = [
  'Summarize the key points.',
  'What steps does the document describe?',
  'What dates or deadlines are mentioned?',
]

export default function Assistant({ library, conversation }) {
  const { documents, loading, error, refresh } = library
  const { messages, pending, ask, clear } = conversation
  const [params, setParams] = useSearchParams()
  const [draft, setDraft] = useState('')
  const textarea = useRef(null)
  const feed = useRef(null)
  const documentId = params.get('document') || ''
  const selected = documents.find((document) => document.document_id === documentId)
  const unavailable = Boolean(documentId && !selected)
  const cannotAsk = pending || unavailable || !documents.length
  const atBottom = useRef(true)

  useEffect(() => {
    if (messages.length && atBottom.current && feed.current) {
      feed.current.scrollTop = feed.current.scrollHeight
    }
  }, [messages, pending])

  function submit(event) {
    event.preventDefault()
    const question = draft.trim()
    if (!question || cannotAsk) return
    atBottom.current = true
    ask(question, documentId, selected?.filename || 'All documents')
    setDraft('')
  }

  return (
    <div className="page assistant-page">
      <div className="page-heading assistant-heading">
        <div>
          <h1>AI Assistant</h1>
          <p>Ask a question and inspect the passages behind each answer.</p>
        </div>
        {messages.length > 0 && (
          <button className="button button-secondary" type="button" onClick={clear} disabled={pending}>
            <MessageSquarePlus size={16} aria-hidden="true" /> New chat
          </button>
        )}
      </div>
      {error && <LibraryError error={error} onRetry={refresh} />}
      <section className="panel chat-panel" aria-label="Document conversation">
        <div className="chat-header">
          <label htmlFor="document-scope"><BookOpen size={17} aria-hidden="true" /> Search in</label>
          <div className="select-wrap">
            <select
              id="document-scope"
              value={documentId}
              onChange={(event) => {
                const value = event.currentTarget.value
                const next = new URLSearchParams(params)
                if (value) next.set('document', value)
                else next.delete('document')
                setParams(next)
              }}
            >
              <option value="">All documents</option>
              {unavailable && <option value={documentId} disabled>{loading ? 'Loading document…' : 'Document unavailable'}</option>}
              {documents.map((document) => <option key={document.document_id} value={document.document_id}>{document.filename}</option>)}
            </select>
            <ChevronDown size={17} aria-hidden="true" />
          </div>
        </div>
        <div
          className="chat-feed"
          ref={feed}
          role="log"
          aria-label="Chat messages"
          onScroll={({ currentTarget }) => {
            atBottom.current = currentTarget.scrollHeight - currentTarget.scrollTop - currentTarget.clientHeight < 60
          }}
        >
          {messages.length ? messages.map((message) => <ChatMessage key={message.id} message={message} />) : (
            <div className="chat-welcome">
              <span className="icon-tile welcome-icon"><Sparkles size={29} aria-hidden="true" /></span>
              <h2>What would you like to know?</h2>
              {loading && !documents.length ? (
                <p role="status">Loading your document library…</p>
              ) : !documents.length && !error ? (
                <>
                  <p>Upload a PDF to ask questions about its contents.</p>
                  <Link className="button button-primary" to="/documents#upload">Upload a PDF</Link>
                </>
              ) : documents.length > 0 && (
                <div className="suggestions" aria-label="Suggested questions">
                  {suggestedQuestions.map((question) => (
                    <button
                      className="button button-secondary"
                      type="button"
                      key={question}
                      onClick={() => { setDraft(question); textarea.current.focus() }}
                    >{question}</button>
                  ))}
                </div>
              )}
            </div>
          )}
          {pending && (
            <div className="chat-pending" role="status">
              <span className="icon-tile message-avatar"><Sparkles size={17} aria-hidden="true" /></span>
              <span><LoaderCircle size={17} className="spinner" aria-hidden="true" /> Checking your documents…</span>
            </div>
          )}
        </div>
        <form className="composer" onSubmit={submit}>
          {unavailable && !loading && <p className="composer-warning">Choose an available document or select All documents.</p>}
          <label htmlFor="question" className="sr-only">Question</label>
          <div className="composer-input">
            <textarea
              id="question"
              ref={textarea}
              rows={2}
              value={draft}
              maxLength={2000}
              placeholder="Ask a question about your documents…"
              aria-describedby="composer-help"
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) submit(event)
              }}
            />
            <button className="button button-primary send-button" type="submit" disabled={cannotAsk || !draft.trim()}>
              <SendHorizontal size={18} aria-hidden="true" /><span>Send</span>
            </button>
          </div>
          <p className="composer-help" id="composer-help">Questions are sent individually. This chat clears when you reload.</p>
        </form>
      </section>
    </div>
  )
}
