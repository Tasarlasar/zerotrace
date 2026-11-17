import { useCallback, useEffect, useState } from 'react'
import { api, can, getSession } from '../../api/client'
import type { IncidentDetail, Member, PairLink } from '../../api/types'
import { fmtDate } from '../../components/Badges'
import { Card, ErrorNote, useAction } from '../../components/Feedback'

function BatchDecision({ m, reload }: { m: Member; reload: () => void }) {
  const s = getSession()
  const [reason, setReason] = useState('')
  const [pick, setPick] = useState('')
  const { run, error } = useAction(reload)
  if (!m.batch.needs_human_confirmation) return null
  return (
    <div className="batch-decision">
      <strong>No confirmed batch. A person must decide.</strong>
      <table className="grid small">
        <thead><tr><th></th><th>Candidate</th><th>Product</th><th>Score</th><th>Share</th></tr></thead>
        <tbody>
          {m.batch.candidates.map((c) => (
            <tr key={c.batch_id}>
              <td>{can(s, 'batch.confirm') && <input type="radio" name={`pick-${m.id}`} aria-label={`Select ${c.batch_code}`} checked={pick === c.batch_id} onChange={() => setPick(c.batch_id)} />}</td>
              <td>{c.batch_code}</td><td>{c.product}</td><td>{c.score?.toFixed(3)}</td><td>{(c.probability * 100).toFixed(0)}%</td>
            </tr>
          ))}
        </tbody>
      </table>
      {can(s, 'batch.confirm') ? (
        <div className="inline-form">
          <label>Reason<input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="what evidence decides it" /></label>
          <button disabled={!pick || !reason.trim()} onClick={() => run(() => api(`/complaints/${m.id}/batch-decision`, { body: { decision: 'confirm', batch_id: pick, reason } }))}>Confirm selected batch</button>
          <button className="secondary" disabled={!reason.trim()} onClick={() => run(() => api(`/complaints/${m.id}/batch-decision`, { body: { decision: 'cannot_determine', reason } }))}>Cannot determine</button>
        </div>
      ) : <span className="muted">Only QI, QM or CSA can confirm a batch.</span>}
      <ErrorNote error={error} />
    </div>
  )
}

export default function Overview({ inc, reload }: { inc: IncidentDetail; reload: () => void }) {
  const s = getSession()
  const [members, setMembers] = useState<Member[]>([])
  const [links, setLinks] = useState<PairLink[]>([])
  const [reason, setReason] = useState('')
  const canSee = can(s, 'incident.view')
  const loadAll = useCallback(() => {
    reload()
    if (canSee) {
      api<{ members: Member[] }>(`/incidents/${inc.id}/members`).then((r) => setMembers(r.members))
      api<{ links: PairLink[] }>(`/incidents/${inc.id}/explanation`).then((r) => setLinks(r.links))
    }
  }, [inc.id, canSee, reload])
  useEffect(() => { if (canSee) loadAll() }, [inc.id, canSee]) // eslint-disable-line react-hooks/exhaustive-deps
  const { run, error } = useAction(loadAll)
  const rd = inc.risk_detail
  const ud = inc.uncertainty_detail
  return (
    <div className="cols">
      <div>
        <Card title="Why this risk">
          {rd ? (
            <table className="grid small">
              <thead><tr><th>Factor</th><th>Value</th><th>Contribution</th></tr></thead>
              <tbody>
                {Object.keys(rd.factors).map((k) => (
                  <tr key={k}><td>{{ S: 'S severity', E: 'E exposure', Rc: 'Rc recurrence', T: 'T trend', A: 'A link strength' }[k] ?? k}</td>
                    <td>{rd.factors[k].toFixed(2)}</td><td>{rd.contributions[k]?.toFixed(1)}</td></tr>
                ))}
              </tbody>
            </table>
          ) : <p className="muted">Not scored yet.</p>}
          {rd?.override && <p className="warn">Override: {rd.override}</p>}
          {inc.trend_note && <p className="muted">{inc.trend_note}</p>}
        </Card>
        <Card title="What we do not know (uncertainty)">
          {ud ? (
            <>
              <table className="grid small">
                <thead><tr><th>Source of doubt</th><th>Share</th></tr></thead>
                <tbody>{Object.entries(ud.terms).map(([k, v]) => <tr key={k}><td>{k.replace(/_/g, ' ')}</td><td>{v.toFixed(2)}</td></tr>)}</tbody>
              </table>
              <ul className="plain">{ud.gaps.map((g, i) => <li key={i}>{g.complaint && <strong>{g.complaint}: </strong>}{g.why}</li>)}</ul>
            </>
          ) : <p className="muted">-</p>}
        </Card>
        <Card title="Status change">
          {inc.allowed_transitions.length === 0 ? <p className="muted">No move is open to your role from {inc.status}.</p> : (
            <div className="inline-form">
              <label>Reason<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
              {inc.allowed_transitions.map((t) => (
                <button key={t.to} disabled={!reason.trim()} onClick={() => run(() => api(`/incidents/${inc.id}/transition`, { body: { to: t.to, reason } }))}>Move to {t.to.replace(/_/g, ' ')}</button>
              ))}
            </div>
          )}
          <ErrorNote error={error} />
        </Card>
      </div>
      <div>
        {!canSee ? <Card title="Complaints"><p className="muted">Your role sees the summary only.</p></Card> : (
          <>
            <Card title="Linked complaints">
              {members.map((m) => (
                <div key={m.id} className="member">
                  <div>
                    <strong>{m.source_id}</strong> <span className="badge status">{m.membership.replace('_', ' ')}</span>{' '}
                    {m.novel && <span className="badge novel">novel</span>} {m.safety_flag && <span className="badge band-critical">possible safety</span>}
                    <span className="muted"> {fmtDate(m.received_at)} · product {m.product} · {m.customer?.name ?? m.customer?.ref ?? ''} · batch {m.reported_batch_text || 'not given'}{m.batch.confirmed_batches.length ? ` (confirmed ${m.batch.confirmed_batches.join(', ')})` : ''}</span>
                  </div>
                  <div>{m.text}</div>
                  <BatchDecision m={m} reload={loadAll} />
                </div>
              ))}
            </Card>
            <Card title="Why these complaints are linked">
              {links.slice(0, 6).map((l, i) => (
                <details key={i} open={i === 0}>
                  <summary>{l.a} and {l.b}: score {l.score.toFixed(2)} ({l.kind})</summary>
                  <table className="grid small">
                    <thead><tr><th>Evidence</th><th>Shared</th><th>Weight</th><th>Adds</th></tr></thead>
                    <tbody>{l.terms.filter((t) => t.contribution !== 0).map((t) => (
                      <tr key={t.term}><td>{t.term.replace(/_/g, ' ')}</td><td>{(t.shared ?? []).join(', ')}</td><td>{t.weight}</td><td>{t.contribution.toFixed(3)}</td></tr>
                    ))}</tbody>
                  </table>
                </details>
              ))}
            </Card>
          </>
        )}
      </div>
    </div>
  )
}
