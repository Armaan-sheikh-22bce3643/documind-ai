import { useCallback, useEffect, useRef, useState } from 'react'
import { askDocuments, errorMessage, getHealth, listDocuments } from './api'

export function useLibrary() {
  const [documents, setDocuments] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const refresh = useCallback(() => setRevision((value) => value + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError('')
    listDocuments(controller.signal).then((result) => {
      if (!controller.signal.aborted) setDocuments(result)
    }).catch((failure) => {
      if (!controller.signal.aborted) {
        setError(errorMessage(failure, 'Could not load your document library.'))
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [revision])

  return { documents, loading, error, refresh }
}

export function useConnection() {
  const [status, setStatus] = useState('checking')

  useEffect(() => {
    const controller = new AbortController()
    let timer
    async function check() {
      const result = await getHealth(controller.signal).then(() => 'online', () => 'offline')
      if (!controller.signal.aborted) {
        setStatus(result)
        timer = window.setTimeout(check, 15_000)
      }
    }
    check()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [])

  return status
}

export function useConversation() {
  const [messages, setMessages] = useState([])
  const [pending, setPending] = useState(false)
  const busy = useRef(false)

  async function ask(question, documentId, scope) {
    if (busy.current) return
    busy.current = true
    setPending(true)
    const id = crypto.randomUUID()
    setMessages((items) => [...items, { id, role: 'user', text: question, scope }])

    try {
      const result = await askDocuments(question, documentId)
      setMessages((items) => [...items, { id: `${id}-answer`, role: 'assistant', ...result }])
    } catch (failure) {
      const answer = errorMessage(failure, 'Could not get an answer. Please try again.')
      setMessages((items) => [...items, { id: `${id}-answer`, role: 'assistant', answer, status: 'error', citations: [] }])
    } finally {
      busy.current = false
      setPending(false)
    }
  }

  return { messages, pending, ask, clear: () => setMessages([]) }
}
