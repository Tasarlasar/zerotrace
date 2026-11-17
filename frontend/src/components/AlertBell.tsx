import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { AlertItem } from '../api/types'
import { fmtDate } from './Badges'

/** Polls /alerts every 5 seconds (FR-093). */
export function AlertBell() {
  const [data, setData] = useState<{ unread: number; alerts: AlertItem[] } | null>(null)
  const [open, setOpen] = useState(false)
  const load = () => api<{ unread: number; alerts: AlertItem[] }>('/alerts?limit=20').then(setData).catch(() => undefined)
  useEffect(() => {
    load()
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [])
  const ack = async (id: string) => {
    await api(`/alerts/${id}/acknowledge`, { method: 'POST', body: {} })
    load()
  }
  return (
    <div className="bell">
      <button aria-label={`Alerts, ${data?.unread ?? 0} unread`} onClick={() => setOpen(!open)}>
        Alerts <span className="badge band-high" data-testid="alert-count">{data?.unread ?? 0}</span>
      </button>
      {open && (
        <div className="bell-panel" role="dialog" aria-label="Alerts">
          {data?.alerts.length ? data.alerts.map((a) => (
            <div key={a.id} className={`alert sev-${a.severity} ${a.acknowledged_by ? 'read' : ''}`}>
              <div className="muted">{fmtDate(a.created_at)} · {a.kind.replace(/_/g, ' ')}</div>
              <div>{a.incident_id ? <Link to={`/incidents/${a.incident_id}`} onClick={() => setOpen(false)}>{a.message}</Link> : a.message}</div>
              {!a.acknowledged_by && <button className="link" onClick={() => ack(a.id)}>Mark read</button>}
            </div>
          )) : <div className="muted">No alerts</div>}
        </div>
      )}
    </div>
  )
}
