import { useEffect, useRef } from 'react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { Activity, BookOpen, CircleCheck, Files, History, LayoutDashboard, ListChecks, Menu, Sparkles, Upload, X } from 'lucide-react'

const navigation = {
  Workspace: [
    { to: '/', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/documents', label: 'Documents', icon: BookOpen },
    { to: '/assistant', label: 'AI Assistant', icon: Sparkles },
  ],
  Intelligence: [
    { to: '/analysis', label: 'Document Analysis', icon: ListChecks },
    { to: '/comparison', label: 'Document Comparison', icon: Files },
    { to: '/workflows', label: 'Workflow History', icon: History, nested: true },
  ],
}

const connectionLabels = {
  online: 'Backend connected',
  checking: 'Checking connection',
  offline: 'Backend offline',
}

function Sidebar({ connection, onNavigate }) {
  return (
    <div className="sidebar-content">
      <Link to="/" className="brand" onClick={onNavigate}>
        <img src="/mark.svg" width="37" height="37" alt="" />
        <span>DocuMind <strong>AI</strong></span>
      </Link>
      <nav aria-label="Main navigation" className="sidebar-nav">
        {Object.entries(navigation).map(([group, items]) => (
          <div key={group} className="sidebar-group">
            <p>{group}</p>
            {items.map(({ to, label, icon: Icon, nested }) => (
              <NavLink key={to} to={to} end={!nested} onClick={onNavigate}>
                <Icon size={18} aria-hidden="true" />
                {label}
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
      <div className="connection" role="status">
        <Activity size={17} aria-hidden="true" />
        <span className="connection-copy">
          <strong>{connectionLabels[connection]}</strong>
          <span>Local API</span>
        </span>
        <span className={`status-dot ${connection}`} aria-hidden="true" />
      </div>
    </div>
  )
}

export function AppShell({ connection, children }) {
  const dialog = useRef(null)
  const { pathname, hash } = useLocation()
  const route = pathname.replace(/\/+$/, '') || '/'
  const matches = ({ to, nested }) => route === to || (nested && route.startsWith(`${to}/`))
  const [group, items] = Object.entries(navigation).find(([, entries]) => entries.some(matches))
    || ['Workspace', navigation.Workspace]
  const page = items.find(matches)?.label || 'Dashboard'

  useEffect(() => {
    document.title = `${page} · DocuMind AI`
    dialog.current?.close()
  }, [page])

  useEffect(() => {
    if (!hash) window.scrollTo(0, 0)
  }, [pathname, hash])

  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 901px)')
    function closeOnDesktop(event) {
      if (event.matches) dialog.current?.close()
    }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [])

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">Skip to content</a>
      <aside className="desktop-sidebar">
        <Sidebar connection={connection} />
      </aside>
      <dialog ref={dialog} className="mobile-drawer" aria-label="Workspace navigation">
        <button className="icon-button drawer-close" aria-label="Close navigation" onClick={() => dialog.current.close()}>
          <X size={19} />
        </button>
        <Sidebar connection={connection} onNavigate={() => dialog.current.close()} />
      </dialog>
      <div className="workspace">
        <header className="topbar">
          <div className="breadcrumb">
            <button className="icon-button menu-button" aria-label="Open navigation" onClick={() => dialog.current.showModal()}>
              <Menu size={21} />
            </button>
            <span className="breadcrumb-root">{group}</span>
            <span className="breadcrumb-divider" aria-hidden="true">/</span>
            <span aria-current="page">{page}</span>
          </div>
          <Link to="/documents#upload" className="button button-secondary header-upload">
            <Upload size={15} aria-hidden="true" /> Upload PDF
          </Link>
        </header>
        <main id="main-content" tabIndex={-1} className="main-content">{children}</main>
      </div>
    </div>
  )
}

export function Toast({ toast, onClose }) {
  useEffect(() => {
    const timer = window.setTimeout(onClose, 6_000)
    return () => window.clearTimeout(timer)
  }, [onClose])

  return (
    <div className="toast" role="status">
      <CircleCheck size={20} aria-hidden="true" />
      <div><strong>{toast.title}</strong><p>{toast.description}</p></div>
      <button type="button" aria-label="Dismiss notification" className="icon-button" onClick={onClose}>
        <X size={17} />
      </button>
    </div>
  )
}
