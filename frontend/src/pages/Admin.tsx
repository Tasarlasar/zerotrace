import { useEffect, useState } from 'react'
import { api, can, getSession } from '../api/client'
import { Card } from '../components/Feedback'

type J = Record<string, unknown>

export default function Admin() {
  const s = getSession()
  const [models, setModels] = useState<J | null>(null)
  const [tpl, setTpl] = useState<{ templates: { code: string; domain: string; title: string; status: string; uses: number; found: number }[] } | null>(null)
  const [policy, setPolicy] = useState<J | null>(null)
  const [audit, setAudit] = useState<{ chain_ok: boolean; events: { id: number; at: string; actor: string; action: string; entity: string }[] } | null>(null)
  useEffect(() => {
    api<J>('/models').then(setModels)
    if (can(s, 'library.view')) api<typeof tpl>('/check-templates').then(setTpl)
    if (can(s, 'config.view')) api<J>('/config/policy').then(setPolicy)
    if (can(s, 'audit.read')) api<typeof audit>('/audit?limit=15').then(setAudit)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div>
      <h1>Admin (read only)</h1>
      <Card title="Models and configuration versions"><pre>{JSON.stringify(models, null, 1)}</pre></Card>
      {audit && (
        <Card title={`Audit log (hash chain ${audit.chain_ok ? 'verified' : 'BROKEN'})`}>
          <table className="grid small"><thead><tr><th>#</th><th>When</th><th>Who</th><th>Action</th><th>Entity</th></tr></thead>
            <tbody>{audit.events.map((e) => <tr key={e.id}><td>{e.id}</td><td>{e.at}</td><td>{e.actor}</td><td>{e.action}</td><td>{e.entity.slice(0, 40)}</td></tr>)}</tbody></table>
        </Card>
      )}
      {tpl && (
        <Card title={`Check library (${tpl.templates.length})`}>
          <table className="grid small"><thead><tr><th>Code</th><th>Domain</th><th>Title</th><th>Status</th><th>Uses</th><th>Found</th></tr></thead>
            <tbody>{tpl.templates.map((t) => <tr key={t.code}><td>{t.code}</td><td>{t.domain}</td><td>{t.title}</td><td>{t.status}</td><td>{t.uses}</td><td>{t.found}</td></tr>)}</tbody></table>
        </Card>
      )}
      {policy && <Card title="Remedy policy"><pre>{JSON.stringify(policy, null, 1).slice(0, 6000)}</pre></Card>}
    </div>
  )
}
