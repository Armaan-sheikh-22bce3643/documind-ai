import axios from 'axios'

function positiveNumber(value, fallback) {
  const parsed = Number(value)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback
}

export const maxPdfBytes = positiveNumber(import.meta.env.VITE_MAX_PDF_UPLOAD_BYTES, 10 * 1024 ** 2)

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api',
  timeout: positiveNumber(import.meta.env.VITE_API_TIMEOUT_MS, 750_000),
})

export async function getHealth(signal) {
  const { data } = await api.get('/health', { signal, timeout: 4_000 })
  if (data?.status !== 'ok') throw new Error('Unexpected health response')
}

export async function listDocuments(signal) {
  const { data } = await api.get('/documents', { signal, timeout: 12_000 })
  if (!Array.isArray(data)) throw new Error('Unexpected document list')
  return data
}

export async function getLibraryStats(signal) {
  const { data } = await api.get('/documents/stats', { signal, timeout: 12_000 })
  return data
}

export async function uploadDocument(file, onUploadProgress) {
  const body = new FormData()
  body.append('file', file)
  const { data } = await api.post('/documents/upload', body, { onUploadProgress })
  if (data?.status !== 'processed' || !data.document_id) throw new Error('Unexpected upload response')
  return data
}

export async function askDocuments(question, documentId) {
  const { data } = await api.post('/rag/ask', { question, document_id: documentId || null })
  if (typeof data?.answer !== 'string' || !Array.isArray(data.citations) ||
      !['answered', 'insufficient_context'].includes(data.status)) {
    throw new Error('Unexpected assistant response')
  }
  return data
}

// Workflow execution is capped at 100 s. Allow extra time for persistence and transport.
const workflowTimeout = 125_000

export async function runWorkflow(type, body) {
  const { data } = await api.post(`/workflows/${type}`, body, { timeout: workflowTimeout })
  return data
}

export async function listWorkflows(limit, offset, signal) {
  const { data } = await api.get('/workflows', { params: { limit, offset }, signal, timeout: 12_000 })
  return data
}

export async function getWorkflow(id, signal) {
  const { data } = await api.get(`/workflows/${encodeURIComponent(id)}`, { signal, timeout: 12_000 })
  return data
}

export function workflowError(error) {
  if (['ECONNABORTED', 'ETIMEDOUT'].includes(error.code) || error.response?.status === 504) {
    return 'The request timed out. The backend may still have completed or saved the workflow. Check Workflow History before running it again.'
  }
  return errorMessage(error, 'Could not run the workflow. Check Workflow History before trying again.')
}

function reportFilename(disposition, id, format) {
  const plain = /(?:^|;)\s*filename=(?:"([^"]*)"|([^;]*))/i.exec(disposition || '')
  const encoded = /(?:^|;)\s*filename\*=UTF-8'[^']*'([^;]+)/i.exec(disposition || '')
  let filename = plain?.[1] ?? plain?.[2]?.trim()
  if (encoded) {
    try {
      filename = decodeURIComponent(encoded[1].trim())
    } catch {
      // Keep the plain filename when the extended value cannot be decoded.
    }
  }
  const extension = `.${format}`
  const safe = filename?.toLowerCase().endsWith(extension) && filename.length <= 200
    && !filename.startsWith('.') && filename === filename.trim()
    && !/[\\/:*?"<>|\p{C}]/u.test(filename)
    && !/^(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)/i.test(filename)
  return safe ? filename : `documind-${id.replace(/[^a-z0-9-]/gi, '')}.${format}`
}

export async function downloadWorkflow(id, format) {
  try {
    const response = await api.get(`/workflows/${encodeURIComponent(id)}/export`, {
      params: { format }, responseType: 'blob', timeout: 30_000,
    })
    const url = URL.createObjectURL(response.data)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = reportFilename(response.headers['content-disposition'], id, format)
    document.body.append(anchor)
    try {
      anchor.click()
    } finally {
      anchor.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1_000)
    }
  } catch (error) {
    const data = error.response?.data
    if (data instanceof Blob && data.type.includes('json')) {
      try {
        error.response.data = JSON.parse(await data.text())
      } catch {
        // Fall back to the HTTP status if the error payload is unreadable.
      }
    }
    throw error
  }
}

export function errorMessage(error, fallback) {
  if (!axios.isAxiosError(error)) return fallback
  if (['ECONNABORTED', 'ETIMEDOUT'].includes(error.code)) {
    return 'The request timed out. Check the local services before trying again.'
  }
  const { status, data } = error.response || {}
  if (typeof data?.detail === 'string') return data.detail
  if (status === 413) return 'The PDF exceeds the server’s upload limit.'
  if (status === 422) return 'Check the submitted information and try again.'
  if (status === 504) return 'The service took too long to respond. Try again shortly.'
  if (!status || status >= 500) return 'Could not reach the service. Check that FastAPI is running and try again.'
  return fallback
}
