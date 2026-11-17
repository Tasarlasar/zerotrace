import { useEffect, useState } from 'react'
import { api, can, getSession } from '../../api/client'
import type { IncidentDetail } from '../../api/types'
import { Counts, ImpactBadge } from '../../components/Badges'
import { Card, ErrorNote, useAction } from '../../components/Feedback'

interface Item { status: string; [k: string]: unknown }
interface ScopeData {
  batch: Item[]; customer: Item[]; material_lot: Item[]; supplier: Item[]; production_run: Item[]; serial_range: Item[]
  deliveries: Record<string, { lines: number; units: number }>
  units_exposed: { confirmed: number; potential: number; unverified: number } | null
  lead_suspect_lots: string[]
  gaps: { kind: string; complaint: string | null; why: string; request?: { who?: string; what?: string } }[]
  status_meaning: Record<string, string>
}

export default function Scope({ inc, reload }: { inc: IncidentDetail; reload: () => void }) {
  const s = getSession()
  const [d, setD] = useState<ScopeData | null>(null)
  const [run_ref, setRun] = useState('')
  const [parameter, setParam] = useState('')
  const load = () => api<ScopeData>(`/incidents/${inc.id}/scope`).then(setD)
  useEffect(() => { load() }, [inc.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const { run, error } = useAction(() => { load(); reload() })
  if (!d) return <p>Loading</p>
  const rows = (items: Item[], cols: [string, string][]) => (
    <table className="grid small">
      <thead><tr><th>Status</th>{cols.map(([, h]) => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{items.map((i, n) => (
        <tr key={n}><td><ImpactBadge status={i.status} /></td>{cols.map(([k]) => <td key={k}>{String(k.split('.').reduce<unknown>((o, p) => (o as Record<string, unknown> | null)?.[p], i) ?? '')}</td>)}</tr>
      ))}</tbody>
    </table>
  )
  return (
    <div className="cols">
      <div>
        <Card title="How to read the status">
          <ul className="plain">{Object.entries(d.status_meaning).map(([k, v]) => <li key={k}><ImpactBadge status={k} /> {v}</li>)}</ul>
          <p>Units exposed: {d.units_exposed ? <Counts c={d.units_exposed} /> : '-'} {d.units_exposed && <span className="muted">({d.units_exposed.confirmed} confirmed, {d.units_exposed.potential} potential, {d.units_exposed.unverified} unverified)</span>}</p>
          <p className="muted">Potential and unverified units are never added to the confirmed total.</p>
        </Card>
        <Card title="Batches">{rows(d.batch, [['product', 'Product'], ['batch_code', 'Batch']])}</Card>
        <Card title="Shared upstream (hypothesis about origin, not a verified cause)">
          {d.material_lot.length ? rows(d.material_lot, [['lot_code', 'Material lot'], ['coverage', 'Covers']]) : <p className="muted">No shared lot found.</p>}
          {d.supplier.length > 0 && rows(d.supplier, [['supplier_code', 'Supplier']])}
          {d.production_run.length > 0 && rows(d.production_run, [['run_ref', 'Run']])}
        </Card>
        {d.serial_range.length > 0 && <Card title="Serial ranges">{rows(d.serial_range, [['batch_code', 'Batch'], ['from', 'From'], ['to', 'To']])}</Card>}
      </div>
      <div>
        <Card title="Customers">
          {d.customer.length ? rows(d.customer, [['customer_ref', 'Ref'], ['customer.name', 'Name']]) : <p className="muted">None.</p>}
          <p className="muted">Delivery lines: {Object.entries(d.deliveries).map(([k, v]) => `${k} ${v.lines} (${v.units} units)`).join(', ')}</p>
        </Card>
        <Card title="Gaps and data requests">
          {d.gaps.length === 0 ? <p className="muted">No gaps.</p> : (
            <ul className="plain">{d.gaps.map((g, i) => <li key={i}><span className="badge impact-potential">{g.kind.replace(/_/g, ' ')}</span> {g.complaint && <strong>{g.complaint}: </strong>}{g.why}{g.request?.who && <span className="muted"> (ask: {g.request.who})</span>}</li>)}</ul>
          )}
        </Card>
        {can(s, 'evidence.write') && (
          <Card title="Attach a process-log window">
            <p className="muted">Reads out-of-specification readings of one logged parameter for one run and widens the suspect serial range. Nothing is guessed.</p>
            <div className="inline-form">
              <label>Run<input value={run_ref} onChange={(e) => setRun(e.target.value)} placeholder="R-L3-1207" /></label>
              <label>Parameter<input value={parameter} onChange={(e) => setParam(e.target.value)} placeholder="capper_head_4_torque" /></label>
              <button disabled={!run_ref || !parameter} onClick={() => run(() => api(`/incidents/${inc.id}/evidence/log-window`, { body: { run_ref, parameter } }))}>Attach</button>
            </div>
            <ErrorNote error={error} />
          </Card>
        )}
      </div>
    </div>
  )
}
