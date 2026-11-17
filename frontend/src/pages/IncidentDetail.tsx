import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, can, getSession } from '../api/client'
import type { IncidentDetail } from '../api/types'
import { RiskUncertainty, StatusBadge } from '../components/Badges'
import Overview from './incident/Overview'
import Investigation from './incident/Investigation'
import Resolution from './incident/Resolution'
import Scope from './incident/Scope'

const TABS = [
  { key: 'overview', label: 'Overview and explanation', perm: 'dashboard.read' },
  { key: 'scope', label: 'Scope', perm: 'incident.view' },
  { key: 'investigation', label: 'Investigation workspace', perm: 'task.complete' },
  { key: 'resolution', label: 'Customer resolution', perm: 'resolution.view' },
]

export default function IncidentDetailPage() {
  const { id = '', tab = 'overview' } = useParams()
  const s = getSession()
  const [inc, setInc] = useState<IncidentDetail | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(() => {
    api<IncidentDetail>(`/incidents/${id}`).then(setInc).catch((e) => setError(e.message))
  }, [id])
  useEffect(() => {
    load()
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [load])
  if (error) return <div className="error" role="alert">{error}</div>
  if (!inc) return <p>Loading</p>
  const tabs = TABS.filter((t) => can(s, t.perm))
  return (
    <div>
      <p><Link to="/">All incidents</Link></p>
      <div className="incident-head">
        <div>
          <h1>{inc.title}</h1>
          <StatusBadge status={inc.status} /> {inc.novel && <span className="badge novel">novel</span>}{' '}
          <span className="muted">{inc.n_complaints} complaints{inc.n_pending_batch ? `, ${inc.n_pending_batch} waiting for a batch decision` : ''}</span>
        </div>
        <RiskUncertainty risk={inc.risk} band={inc.band} uncertainty={inc.uncertainty} label={inc.uncertainty_label} />
      </div>
      <nav className="tabs" aria-label="Incident sections">
        {tabs.map((t) => (
          <Link key={t.key} to={`/incidents/${id}/${t.key}`} className={tab === t.key ? 'active' : ''} aria-current={tab === t.key ? 'page' : undefined}>{t.label}</Link>
        ))}
      </nav>
      {tab === 'overview' && <Overview inc={inc} reload={load} />}
      {tab === 'scope' && <Scope inc={inc} reload={load} />}
      {tab === 'investigation' && <Investigation inc={inc} reload={load} />}
      {tab === 'resolution' && <Resolution inc={inc} reload={load} />}
    </div>
  )
}
