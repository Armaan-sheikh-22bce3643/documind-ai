import { useEffect, useRef, useState } from 'react'
import { errorMessage, getWorkflow, listWorkflows, runWorkflow, workflowError } from './api'

export const operations = [
  ['obligations', 'Obligations', 'Required actions and conditions'],
  ['deadlines', 'Deadlines', 'Dates, durations, and recurring deadlines'],
  ['financial_requirements', 'Financial requirements', 'Costs, fees, and payment terms'],
  ['risk_indicators', 'Risk indicators', 'Stated risks and possible conflicts'],
  ['responsibilities', 'Responsibilities', 'Assigned parties and their duties'],
]

export const workflowTypeLabels = { analyze: 'Analysis', compare: 'Comparison' }
export const statusLabels = {
  completed: 'Completed', partial: 'Partial', running: 'Running', failed: 'Failed', interrupted: 'Interrupted',
}

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export function formatDate(value) {
  const date = value && new Date(value)
  return date && !Number.isNaN(date.valueOf()) ? dateTime.format(date) : '—'
}

export function formatDuration(ms) {
  if (!Number.isFinite(ms)) return '—'
  if (ms < 1000) return `${ms} ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`
  const secs = Math.floor(ms / 1000)
  return `${Math.floor(secs / 60)}m ${secs % 60}s`
}

export function workflowDocuments(record, library) {
  const { result } = record
  const find = (id) => library.find(({ document_id }) => document_id === id)?.filename || id
  return record.workflow_type === 'analyze'
    ? [result?.coverage.document.filename || find(record.document_id)]
    : [
      result?.document_a.document.filename || find(record.document_a_id),
      result?.document_b.document.filename || find(record.document_b_id),
    ]
}

export function useWorkflowExecution() {
  const busy = useRef(false)
  const [active, setActive] = useState(null)
  const [runs, setRuns] = useState({})
  const [revision, setRevision] = useState(0)

  async function submit(type, payload) {
    if (busy.current) return
    busy.current = true
    setActive({ type, started: Date.now() })
    setRuns((current) => ({ ...current, [type]: null }))
    try {
      const record = await runWorkflow(type, payload)
      setRuns((current) => ({ ...current, [type]: { record } }))
    } catch (error) {
      setRuns((current) => ({ ...current, [type]: { error: workflowError(error) } }))
    } finally {
      busy.current = false
      setActive(null)
      setRevision((current) => current + 1)
    }
  }

  return { active, runs, revision, submit }
}

export function useWorkflowPage(limit, offset, revision = 0) {
  const [state, setState] = useState({ records: [], loading: true, error: '' })
  const [refreshCount, setRefreshCount] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setState({ records: [], loading: true, error: '' })
    listWorkflows(limit, offset, controller.signal).then((records) => {
      if (!controller.signal.aborted) setState({ records, loading: false, error: '' })
    }).catch((error) => {
      if (!controller.signal.aborted) {
        setState({ records: [], loading: false, error: errorMessage(error, 'Could not load workflow history.') })
      }
    })
    return () => controller.abort()
  }, [limit, offset, revision, refreshCount])

  return { ...state, refresh: () => setRefreshCount((count) => count + 1) }
}

export function useHistoricalWorkflow(id) {
  const [state, setState] = useState(null)
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    getWorkflow(id, controller.signal).then((record) => {
      if (!controller.signal.aborted) setState({ id, revision, record })
    }).catch((error) => {
      if (!controller.signal.aborted) {
        setState({ id, revision, error: errorMessage(error, 'Could not open this workflow.') })
      }
    })
    return () => controller.abort()
  }, [id, revision])

  return {
    ...(state?.id === id && state.revision === revision ? state : { loading: true }),
    refresh: () => setRevision((count) => count + 1),
  }
}
