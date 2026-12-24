import { ChevronDown, CircleAlert, FileText, Info, Sparkles, UserRound } from 'lucide-react'

function AnswerText({ answer, citations, messageId }) {
  const known = new Set(citations.map(({ citation_id }) => citation_id))
  return answer.split(/(\[S\d+\])/).map((part, index) => {
    const id = part.slice(1, -1)
    if (!part.startsWith('[') || !known.has(id)) return part
    const target = `${messageId}-${id}`
    return (
      <button
        type="button"
        className="citation-marker"
        key={index}
        aria-label={`Show source ${id}`}
        onClick={() => {
          const card = document.getElementById(target)
          if (card) {
            card.open = true
            card.querySelector('summary')?.focus({ preventScroll: true })
            card.scrollIntoView({ block: 'nearest' })
          }
        }}
      >{id}</button>
    )
  })
}

function Sources({ citations, messageId }) {
  return (
    <div className="sources">
      <h3>{citations.length === 1 ? 'Source' : 'Sources'}</h3>
      {citations.map(({ citation_id: id, filename, page_number: page, content }) => (
        <details className="source-card" key={id} id={`${messageId}-${id}`}>
          <summary>
            <FileText size={16} aria-hidden="true" />
            <span className="source-id">{id}</span>
            <strong>{filename}</strong>
            <span className="source-page">Page {page}</span>
            <ChevronDown size={16} className="source-chevron" aria-hidden="true" />
          </summary>
          <blockquote>{content}</blockquote>
        </details>
      ))}
    </div>
  )
}

export default function ChatMessage({ message }) {
  const user = message.role === 'user'
  const Icon = user ? UserRound : Sparkles
  const notEnough = message.status === 'insufficient_context'
  const error = message.status === 'error'

  return (
    <article className={`chat-message ${user ? 'message-user' : 'message-assistant'}`}>
      <span className="icon-tile message-avatar"><Icon size={17} aria-hidden="true" /></span>
      <div className="message-content">
        <div className="message-meta">
          <strong>{user ? 'You' : 'DocuMind AI'}</strong>
          {user && <span title={message.scope}>{message.scope}</span>}
        </div>
        {user ? <p className="message-text">{message.text}</p> : (
          <>
            <p className={`message-text${error || notEnough ? ' message-notice' : ''}`}>
              {error && <span className="message-flag"><CircleAlert size={17} aria-hidden="true" /> Request failed</span>}
              {notEnough && <span className="message-flag"><Info size={17} aria-hidden="true" /> Insufficient context</span>}
              <AnswerText answer={message.answer} citations={message.citations} messageId={message.id} />
            </p>
            {message.citations.length > 0 && <Sources citations={message.citations} messageId={message.id} />}
          </>
        )}
      </div>
    </article>
  )
}
