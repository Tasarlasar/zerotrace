import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, can, getSession } from '../api/client'
import type { ApprovalTask, IncidentSummary } from '../api/types'
import { Counts, RiskUncertainty, StatusBadge, fmtDate } from '../components/Badges'
import { Card } from '../components/Feedback'

export default function CommandCentre() {
  const s = getSession()
  const [data, setData] = useState<{ total: number; items: IncidentSummary[]; ranking: string } | null>(null)
  const [tasks, setTasks] = useState<ApprovalTask[]>([])
  const [error, setError] = useState('')
  const load = () => {
    api<{ total: number; items: IncidentSummary[]; ranking: string }>('/incidents').then(setData).catch((e) => setError(e.message))
    api<{ tasks: ApprovalTask[] }>('/approval-tasks').then((r) => setTasks(r.tasks)).catch(() => undefined)
  }
  useEffect(() => {
    load()
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [])
  const showCustomers = can(s, 'incident.view')
  return (
    <div>
      <h1>Incident command centre</h1>
      <p className="muted">
        Open incidents ranked by risk plus 10 times uncertainty. Risk and uncertainty are separate numbers.
        Scope counts are <span className="badge impact-confirmed">confirmed</span>{' '}
        <span className="badge impact-potential">potential</span>{' '}
        <span className="badge impact-unverified">unverified</span>.
      </p>
      {error && <div className="error" role="alert">{error}</div>}
      {tasks.length > 0 && (
        <Card title={`Awaiting a person's decision (${tasks.length})`}>
          <ul className="plain">
            {tasks.slice(0, 6).map((t) => (
              <li key={t.id}>
                {t.urgent && <span className="badge band-critical">urgent</span>} <span className="badge status">{t.kind.replace(/_/g, ' ')}</span>{' '}
                {t.incident_id ? <Link to={`/incidents/${t.incident_id}/${t.kind === 'containment' ? 'investigation' : 'resolution'}`}>{t.summary}</Link> : t.summary}
              </li>
            ))}
          </ul>
        </Card>
      )}
      <table className="grid" aria-label="Incidents">
        <thead>
          <tr>
            <th>#</th><th>Incident</th><th>Status</th><th>Risk and uncertainty</th>
            <th>Complaints</th><th>Batches</th><th>Customers</th><th>Window</th><th>Open approvals</th>
          </tr>
        </thead>
        <tbody>
          {data?.items.map((i, n) => (
            <tr key={i.id}>
              <td>{n + 1}</td>
              <td>
                <Link to={`/incidents/${i.id}`}>{i.title.replace('Candidate incident: ', '')}</Link>
                {i.novel && <> <span className="badge novel" title="far from every historical complaint">novel</span></>}
              </td>
              <td><StatusBadge status={i.status} /></td>
              <td><RiskUncertainty risk={i.risk} band={i.band} uncertainty={i.uncertainty} label={i.uncertainty_label} /></td>
              <td>{i.n_complaints}{i.n_pending_batch > 0 && <span className="muted"> ({i.n_pending_batch} batch pending)</span>}</td>
              <td><Counts c={i.scope.batch} /></td>
              <td>{showCustomers || can(s, 'incident.view_customer') ? <Counts c={i.scope.customer} /> : <span className="muted">hidden</span>}</td>
              <td className="muted">{fmtDate(i.first_complaint_at)} to {fmtDate(i.last_complaint_at)}</td>
              <td>{i.pending_approvals || '-'}</td>
            </tr>
          ))}
          {data && data.items.length === 0 && <tr><td colSpan={9} className="muted">No open incidents.</td></tr>}
        </tbody>
      </table>
    </div>
  )
}
