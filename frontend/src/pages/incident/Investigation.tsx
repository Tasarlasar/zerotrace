import { useCallback, useEffect, useState } from 'react'
import { api, can, getSession } from '../../api/client'
import type { ApprovalTask, IncidentDetail } from '../../api/types'
import { Card, ErrorNote, useAction } from '../../components/Feedback'
import { VerifyButton } from '../../components/VerifyButton'

interface Check { id: string; rank: number; code: string | null; title: string; domain: string; why: string | null; owner: string | null
  owner_role: string; status: string; outcome: string | null; result: string | null; data_available: boolean; evidence_required: string | null }
interface Plan { plan_version: number; checks: Check[]; data_requests: Check[] }
interface Link { link_id: string; direction: string; weight: string; evidence: { source_ref: string; description: string; source_kind: string } }
interface Hyp { id: string; statement: string; domain: string | null; state: string; created_by: string; proposed_cause: boolean
  score: { score: number; supporting: number; contradicting: number; prior: number }; links: Link[]; qualifying_evidence: number
  verified_by?: string; rationale?: string }
interface Evidence { id: string; source_ref: string; source_kind: string; description: string; weight: string; ref_resolved: boolean; added_by: string }
interface Inv { hypotheses: Hyp[]; verified_findings: Hyp[]; evidence: Evidence[]; note: string }

const KINDS = ['lab_report', 'supplier_change_notice', 'process_log', 'maintenance_record', 'audit_report', 'inspection', 'customer_sample', 'other']

function CheckRow({ c, reload }: { c: Check; reload: () => void }) {
  const s = getSession()
  const [open, setOpen] = useState(false)
  const [result, setResult] = useState('')
  const [outcome, setOutcome] = useState('no_finding')
  const [na, setNa] = useState('')
  const { run, error } = useAction(() => { setOpen(false); reload() })
  const done = c.status === 'done'
  return (
    <>
      <tr className={done ? 'done' : ''}>
        <td>{c.rank}</td>
        <td><strong>{c.code}</strong> {c.title}</td>
        <td><span className="badge status">{c.domain}</span></td>
        <td>{c.why}{!c.data_available && <span className="warn"> Data not available yet.</span>}</td>
        <td>{c.owner_role}</td>
        <td>{done ? `${c.outcome?.replace('_', ' ')}: ${c.result ?? ''}` : (can(s, 'task.complete') && <button className="secondary" onClick={() => setOpen(!open)}>Record result</button>)}</td>
      </tr>
      {open && !done && (
        <tr><td colSpan={6}>
          <div className="inline-form">
            <label>Result<input value={result} onChange={(e) => setResult(e.target.value)} /></label>
            <label>Outcome<select value={outcome} onChange={(e) => setOutcome(e.target.value)}><option value="no_finding">no finding</option><option value="finding">finding</option></select></label>
            <button disabled={!result.trim()} onClick={() => run(() => api(`/tasks/${c.id}/complete`, { body: { result, outcome } }))}>Save</button>
            <label>or not available, because<input value={na} onChange={(e) => setNa(e.target.value)} /></label>
            <button className="secondary" disabled={!na.trim()} onClick={() => run(() => api(`/tasks/${c.id}/complete`, { body: { not_available_reason: na } }))}>Not available</button>
          </div>
          <ErrorNote error={error} />
        </td></tr>
      )}
    </>
  )
}

function HypothesisCard({ h, reload }: { h: Hyp; reload: () => void }) {
  const s = getSession()
  const { run, error } = useAction(reload)
  return (
    <div className="hyp">
      <div><span className="badge status">{h.state}</span> {h.domain && <span className="badge">{h.domain}</span>} <strong>{h.statement}</strong></div>
      <div className="muted">Raised by {h.created_by}. Evidence score {h.score.score} = supporting {h.score.supporting} - contradicting {h.score.contradicting} + prior {h.score.prior}. Qualifying evidence for verification: {h.qualifying_evidence}.</div>
      <ul className="plain">{h.links.map((l) => <li key={l.link_id}>{l.direction} ({l.weight}): {l.evidence.description} <span className="muted">[{l.evidence.source_ref}]</span></li>)}</ul>
      <div className="actions">
        {can(s, 'hypothesis.write') && ['investigating', 'supported', 'refuted'].filter((x) => x !== h.state).map((st) => (
          <button key={st} className="secondary" onClick={() => run(() => api(`/hypotheses/${h.id}/state`, { body: { state: st, reason: `set to ${st} in the workspace` } }))}>Mark {st}</button>
        ))}
        {can(s, 'incident.write') && !h.proposed_cause && (h.state === 'investigating' || h.state === 'supported') && (
          <button onClick={() => run(() => api(`/hypotheses/${h.id}/propose-cause`, { body: { reason: 'evidence supports this cause' } }))}>Propose as cause</button>
        )}
        {h.proposed_cause && <span className="badge impact-potential">proposed as cause, awaiting QM</span>}
        <VerifyButton canVerify={can(s, 'hypothesis.verify') && h.proposed_cause} onVerify={(reason) => run(() => api(`/hypotheses/${h.id}/verify`, { body: { reason } }))} />
      </div>
      <ErrorNote error={error} />
    </div>
  )
}

function EvidenceForm({ inc, hyps, reload }: { inc: string; hyps: Hyp[]; reload: () => void }) {
  const [f, setF] = useState({ source_ref: '', description: '', weight: 'medium', source_kind: 'lab_report' })
  const [hid, setHid] = useState('')
  const [dir, setDir] = useState('supports')
  const { run, error } = useAction(() => { setF({ ...f, source_ref: '', description: '' }); reload() })
  return (
    <div>
      <div className="inline-form stack">
        <label>Source reference<input value={f.source_ref} onChange={(e) => setF({ ...f, source_ref: e.target.value })} placeholder="e.g. supplier_change:ID or lab report number" /></label>
        <label>What it shows<input value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></label>
        <label>Kind<select value={f.source_kind} onChange={(e) => setF({ ...f, source_kind: e.target.value })}>{KINDS.map((k) => <option key={k}>{k}</option>)}</select></label>
        <label>Weight<select value={f.weight} onChange={(e) => setF({ ...f, weight: e.target.value })}><option>low</option><option>medium</option><option>high</option></select></label>
        <label>Link to hypothesis (optional)<select value={hid} onChange={(e) => setHid(e.target.value)}><option value="">none</option>{hyps.map((h) => <option key={h.id} value={h.id}>{h.domain}: {h.statement.slice(0, 50)}</option>)}</select></label>
        <label>Direction<select value={dir} onChange={(e) => setDir(e.target.value)}><option>supports</option><option>contradicts</option></select></label>
        <button disabled={!f.source_ref.trim() || !f.description.trim()} onClick={() => run(async () => {
          const ev = await api<{ id: string }>(`/incidents/${inc}/evidence`, { body: f })
          if (hid) await api(`/hypotheses/${hid}/evidence-links`, { body: { evidence_id: ev.id, direction: dir } })
        })}>Add evidence</button>
      </div>
      <ErrorNote error={error} />
    </div>
  )
}

export default function Investigation({ inc, reload }: { inc: IncidentDetail; reload: () => void }) {
  const s = getSession()
  const [plan, setPlan] = useState<Plan | null>(null)
  const [inv, setInv] = useState<Inv | null>(null)
  const [cont, setCont] = useState<ApprovalTask[]>([])
  const load = useCallback(() => {
    reload()
    api<Plan>(`/incidents/${inc.id}/check-plan`).then(setPlan).catch(() => undefined)
    if (can(s, 'incident.view')) {
      api<Inv>(`/incidents/${inc.id}/investigation`).then(setInv)
      api<{ tasks: ApprovalTask[] }>(`/incidents/${inc.id}/containment`).then((r) => setCont(r.tasks))
    }
  }, [inc.id, reload]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [inc.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const { run, error } = useAction(load)
  const [reason, setReason] = useState('')
  return (
    <div>
      <Card title={`Ordered checks (plan version ${plan?.plan_version ?? 0})`} right={can(s, 'incident.write') && (
        <span>
          <button onClick={() => run(() => api(`/incidents/${inc.id}/check-plan`, { body: {} }))}>{plan && plan.plan_version > 0 ? 'Regenerate plan' : 'Generate check plan'}</button>{' '}
          {plan && plan.plan_version > 0 && <button className="secondary" onClick={() => run(() => api(`/incidents/${inc.id}/check-plan/reorder`, { body: {} }))}>Re-rank after evidence</button>}
        </span>
      )}>
        <ErrorNote error={error} />
        {plan && plan.checks.length > 0 ? (
          <table className="grid small" aria-label="Check plan">
            <thead><tr><th>#</th><th>Check</th><th>Domain</th><th>Why proposed</th><th>Owner</th><th>Result</th></tr></thead>
            <tbody>{plan.checks.map((c) => <CheckRow key={c.id} c={c} reload={load} />)}</tbody>
          </table>
        ) : <p className="muted">No plan yet. Generate one to get ordered checks with reasons.</p>}
        {plan && plan.data_requests.length > 0 && (
          <><h4>Data to request</h4><ul className="plain">{plan.data_requests.map((d) => <li key={d.id}>{d.title} <span className="muted">{d.why}</span></li>)}</ul></>
        )}
      </Card>
      {inv && (
        <div className="cols">
          <Card title="Hypotheses (unproven)">
            <div className="hyp-list unproven">
              {inv.hypotheses.map((h) => <HypothesisCard key={h.id} h={h} reload={load} />)}
              {inv.hypotheses.length === 0 && <p className="muted">None yet. Generate the check plan to seed competing hypotheses.</p>}
            </div>
          </Card>
          <div>
            <Card title="Verified findings">
              <div className="hyp-list verified">
                {inv.verified_findings.length ? inv.verified_findings.map((h) => (
                  <div key={h.id} className="hyp"><span className="badge impact-confirmed">verified by {h.verified_by}</span> <strong>{h.statement}</strong><div className="muted">{h.rationale}</div></div>
                )) : <p className="muted">Nothing verified. A QM verifies a cause only with high-weight, source-referenced evidence that is independent of the complaints.</p>}
              </div>
            </Card>
            <Card title="Evidence">
              <ul className="plain">{inv.evidence.map((e) => (
                <li key={e.id}><span className="badge status">{e.source_kind}</span> <span className="badge">{e.weight}</span> {e.description} <span className="muted">[{e.source_ref}]{e.ref_resolved ? '' : ' (reference not found in ZeroTrace)'} by {e.added_by}</span></li>
              ))}</ul>
              {can(s, 'evidence.write') && <EvidenceForm inc={inc.id} hyps={inv.hypotheses} reload={load} />}
            </Card>
          </div>
        </div>
      )}
      {can(s, 'incident.view') && (
        <Card title="Containment (a recommendation: a person performs any hold)" right={can(s, 'incident.write') && <button onClick={() => run(() => api(`/incidents/${inc.id}/containment/recommend`, { body: {} }))}>Recommend containment</button>}>
          {cont.length === 0 && <p className="muted">No containment recommendation yet.</p>}
          {cont.map((t) => (
            <div key={t.id} className="hyp">
              <span className="badge status">{t.status}</span> <strong>{t.summary}</strong>
              <div className="muted">ZeroTrace changes no stock status anywhere.</div>
              {t.status === 'pending' && can(s, 'containment.approve') && (
                <div className="inline-form">
                  <label>Reason<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
                  <button disabled={!reason.trim()} onClick={() => run(() => api(`/approval-tasks/${t.id}/containment`, { body: { approve: true, reason } }))}>Approve hold</button>
                  <button className="secondary" disabled={!reason.trim()} onClick={() => run(() => api(`/approval-tasks/${t.id}/containment`, { body: { approve: false, reason } }))}>Reject</button>
                </div>
              )}
              {t.status === 'pending' && !can(s, 'containment.approve') && <div className="muted">Waiting for a QM.</div>}
            </div>
          ))}
        </Card>
      )}
    </div>
  )
}
