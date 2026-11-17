import { useEffect, useState } from 'react'
import { api, can, getSession } from '../api/client'
import type { Member } from '../api/types'
import { ErrorNote, useAction } from '../components/Feedback'

export default function ReviewQueue() {
  const s = getSession()
  const [items, setItems] = useState<Member[]>([])
  const [cats, setCats] = useState<string[]>([])
  const [pick, setPick] = useState<Record<string, string>>({})
  const load = () => api<{ items: Member[] }>('/review-queue?limit=50').then((r) => setItems(r.items))
  useEffect(() => {
    load()
    api<{ categories?: string[] }>('/models').then((r) => setCats(r.categories ?? []))
  }, [])
  const { run, error } = useAction(load)
  return (
    <div>
      <h1>Review queue</h1>
      <p className="muted">Complaints the classifier is unsure about, labelled novel, or flagged for possible safety. A person sets the category; it is kept as training data.</p>
      <ErrorNote error={error} />
      <table className="grid small" aria-label="Review queue">
        <thead><tr><th>Complaint</th><th>Text</th><th>Why</th><th>Model label</th><th>Set category</th></tr></thead>
        <tbody>
          {items.map((c) => (
            <tr key={c.id}>
              <td>{c.source_id}<div className="muted">{c.received_at.slice(0, 10)}</div></td>
              <td>{c.text}</td>
              <td>{(c as unknown as { review_reason?: string }).review_reason}</td>
              <td>{c.labels.filter((l) => l.primary).map((l) => `${l.label}${l.confidence ? ` ${l.confidence.toFixed(2)}` : ''}`).join(', ')}</td>
              <td>{can(s, 'complaint.view') && (
                <span className="inline-form">
                  <select aria-label={`Category for ${c.source_id}`} value={pick[c.id] ?? ''} onChange={(e) => setPick({ ...pick, [c.id]: e.target.value })}>
                    <option value="">choose</option>{cats.map((k) => <option key={k}>{k}</option>)}
                  </select>
                  <button disabled={!pick[c.id]} onClick={() => run(() => api(`/complaints/${c.id}/labels`, { body: { label: pick[c.id] } }))}>Save</button>
                </span>)}
              </td>
            </tr>
          ))}
          {items.length === 0 && <tr><td colSpan={5} className="muted">Queue is empty.</td></tr>}
        </tbody>
      </table>
    </div>
  )
}
