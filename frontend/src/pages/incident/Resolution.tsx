import { useCallback, useEffect, useState } from 'react'
import { api, can, getSession } from '../../api/client'
import type { ApprovalTask, IncidentDetail } from '../../api/types'
import { fmtDate } from '../../components/Badges'
import { Card, ErrorNote, useAction } from '../../components/Feedback'

interface Draft { id: string; kind: string; subject: string; body: string; status: string; generator: string; approved_by: string | null }
interface Res {
  id: string; status: string; tier: string; option: string | null; rule_id: string | null; origin: string; explanation: string | null
  flags: { rule_id?: string; text?: string }[] | null; blocked_reason: string | null; can_approve: boolean; safety_blocked: boolean
  customer: { ref: string; name?: string } | null; complaint: { source_id: string } | null; drafts: Draft[]
  sla: { state: string; due_at: string; elapsed_fraction: number; target_business_hours: number } | null
  approvals: { approver: string; role: string; decision: string }[]
}
interface Data { policy_version: number; resolutions: Res[]; safety_tasks: ApprovalTask[]; note: string }

function ResCard({ r, reload }: { r: Res; reload: () => void }) {
  const s = getSession()
  const [reason, setReason] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const { run, error } = useAction(reload)
  return (
    <div className="res">
      <div className="res-head">
        <strong>{r.customer?.name ?? r.customer?.ref ?? 'customer'}</strong>{' '}
        <span className="muted">{r.complaint ? `complaint ${r.complaint.source_id}` : 'proactive outreach, no complaint'}</span>
      </div>
      <div>
        <span className="badge status">tier {r.tier}</span> <span className="badge">{r.option?.replace(/_/g, ' ')}</span>{' '}
        <span className={`badge ${r.status === 'proposed' ? 'impact-unverified' : 'impact-confirmed'}`}>{r.status}</span>{' '}
        {r.rule_id && <span className="muted">rule {r.rule_id}</span>}
        {r.sla && <span className={`badge sla-${r.sla.state}`} title={`target ${r.sla.target_business_hours} business hours`}> SLA {r.sla.state.replace('_', ' ')} (due {fmtDate(r.sla.due_at)})</span>}
      </div>
      {r.explanation && <div className="muted">{r.explanation}</div>}
      {r.flags && r.flags.length > 0 && <div className="warn">Flags (for a person to weigh, never a refusal): {r.flags.map((f) => f.text ?? f.rule_id).join('; ')}</div>}
      {r.blocked_reason && <div className="blocked" role="status">Blocked: {r.blocked_reason}</div>}
      {r.safety_blocked && <div className="error">Safety review pending: no remedy or message until a QM acknowledges.</div>}
      <div className="actions">
        {r.status === 'proposed' && r.can_approve && !r.safety_blocked && (
          <>
            <label className="inline">Reason<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
            <button disabled={!reason.trim()} onClick={() => run(() => api(`/resolutions/${r.id}/approve`, { body: { reason } }))}>Approve remedy</button>
            <button className="secondary" disabled={!reason.trim()} onClick={() => run(() => api(`/resolutions/${r.id}/reject`, { body: { reason } }))}>Reject</button>
          </>
        )}
        {r.status === 'proposed' && !r.can_approve && <span className="muted">Your role cannot approve a tier {r.tier} remedy.</span>}
        {r.status === 'approved' && can(s, 'remedy.manage') && <button onClick={() => run(() => api(`/resolutions/${r.id}/advance`, { body: { to: 'offered', note: 'offer sent after approval' } }))}>Mark offered</button>}
      </div>
      {r.drafts.map((d) => (
        <div key={d.id} className="draft">
          <button className="link" onClick={() => setOpen(open === d.id ? null : d.id)}>{d.kind.replace(/_/g, ' ')}: {d.subject}</button>{' '}
          <span className={`badge ${d.status === 'sent' ? 'impact-confirmed' : 'status'}`}>{d.status}</span>
          {open === d.id && <pre>{d.body}</pre>}
          <span className="actions">
            {d.status === 'draft' && can(s, 'message.approve') && <button className="secondary" onClick={() => run(() => api(`/drafts/${d.id}/approve`, { body: {} }))}>Approve text</button>}
            {d.status === 'approved' && can(s, 'message.send_approved') && <button onClick={() => run(() => api(`/drafts/${d.id}/send`, { body: {} }))}>Send approved message</button>}
          </span>
        </div>
      ))}
      <ErrorNote error={error} />
    </div>
  )
}

export default function Resolution({ inc, reload }: { inc: IncidentDetail; reload: () => void }) {
  const s = getSession()
  const [d, setD] = useState<Data | null>(null)
  const [note, setNote] = useState('')
  const load = useCallback(() => { reload(); api<Data>(`/incidents/${inc.id}/resolutions`).then(setD) }, [inc.id, reload]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [inc.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const { run, error } = useAction(load)
  if (!d) return <p>Loading</p>
  const by = (st: string) => d.resolutions.filter((r) => r.status === st).length
  return (
    <div>
      <Card title="Customer resolution">
        <p>{d.note}</p>
        <p className="muted">Policy version {d.policy_version}. {d.resolutions.length} recommended remedies: {by('proposed')} waiting for approval, {by('approved')} approved, {by('offered')} offered. Messages are drafts until a person approves them, and nothing leaves ZeroTrace except an approved message written to the outbox.</p>
        {can(s, 'remedy.propose') && <button className="secondary" onClick={() => run(() => api(`/incidents/${inc.id}/resolutions/propose`, { body: { proactive: true } }))}>Propose outreach to customers in scope who have not complained</button>}
        <ErrorNote error={error} />
      </Card>
      {d.safety_tasks.filter((t) => t.status === 'pending').map((t) => (
        <Card key={t.id} title="Safety review needed">
          <p className="error">{t.summary}</p>
          {can(s, 'safety.acknowledge') ? (
            <div className="inline-form">
              <label>What was reviewed<input value={note} onChange={(e) => setNote(e.target.value)} /></label>
              <button disabled={!note.trim()} onClick={() => run(() => api(`/approval-tasks/${t.id}/safety-acknowledge`, { body: { note } }))}>Acknowledge safety review</button>
            </div>
          ) : <p className="muted">Only a QM can acknowledge.</p>}
        </Card>
      ))}
      <div className="res-list">{d.resolutions.map((r) => <ResCard key={r.id} r={r} reload={load} />)}</div>
    </div>
  )
}
