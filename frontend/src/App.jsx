import { useCallback, useState } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { AppShell, Toast } from './components/AppShell'
import { useConnection, useConversation, useLibrary } from './hooks'
import Dashboard from './pages/Dashboard'
import Documents from './pages/Documents'
import Assistant from './pages/Assistant'
import { Analysis, Comparison } from './pages/WorkflowForms'
import { HistoricalWorkflow, WorkflowHistory } from './pages/WorkflowHistory'
import { useWorkflowExecution } from './workflows'

export default function App() {
  const library = useLibrary()
  const connection = useConnection()
  const conversation = useConversation()
  const execution = useWorkflowExecution()
  const [toast, setToast] = useState(null)
  const dismissToast = useCallback(() => setToast(null), [])

  function notify(title, description) {
    setToast({ title, description, id: crypto.randomUUID() })
  }

  return (
    <AppShell connection={connection}>
      <Routes>
        <Route path="/" element={<Dashboard library={library} connection={connection} revision={execution.revision} />} />
        <Route path="/documents" element={<Documents library={library} notify={notify} />} />
        <Route path="/assistant" element={<Assistant library={library} conversation={conversation} />} />
        <Route path="/analysis" element={<Analysis library={library} execution={execution} />} />
        <Route path="/comparison" element={<Comparison library={library} execution={execution} />} />
        <Route path="/workflows" element={<WorkflowHistory library={library} revision={execution.revision} />} />
        <Route path="/workflows/:workflowId" element={<HistoricalWorkflow />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      {toast && <Toast key={toast.id} toast={toast} onClose={dismissToast} />}
    </AppShell>
  )
}
