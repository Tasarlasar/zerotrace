import type { ReactNode } from 'react'
import { NavLink, Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import { can, getSession, setSession } from './api/client'
import { AlertBell } from './components/AlertBell'
import Admin from './pages/Admin'
import CommandCentre from './pages/CommandCentre'
import IncidentDetailPage from './pages/IncidentDetail'
import Login from './pages/Login'
import QualityOverview from './pages/QualityOverview'
import ReviewQueue from './pages/ReviewQueue'

function Shell({ children }: { children: ReactNode }) {
  const s = getSession()
  const nav = useNavigate()
  if (!s) return <Navigate to="/login" replace />
  return (
    <>
      <header className="topbar">
        <strong className="brand">ZeroTrace</strong>
        <nav aria-label="Main">
          <NavLink to="/" end>Incident command centre</NavLink>
          <NavLink to="/quality">Quality overview</NavLink>
          {can(s, 'complaint.view') && <NavLink to="/review">Review queue</NavLink>}
          {(can(s, 'audit.read') || can(s, 'config.view')) && <NavLink to="/admin">Admin</NavLink>}
        </nav>
        <span className="spacer" />
        <AlertBell />
        <span className="who">{s.username} <span className="badge status">{s.role}</span></span>
        <button className="link" onClick={() => { setSession(null); nav('/login') }}>Sign out</button>
      </header>
      <main>{children}</main>
    </>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/" element={<Shell><CommandCentre /></Shell>} />
      <Route path="/incidents/:id" element={<Shell><IncidentDetailPage /></Shell>} />
      <Route path="/incidents/:id/:tab" element={<Shell><IncidentDetailPage /></Shell>} />
      <Route path="/quality" element={<Shell><QualityOverview /></Shell>} />
      <Route path="/review" element={<Shell><ReviewQueue /></Shell>} />
      <Route path="/admin" element={<Shell><Admin /></Shell>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
