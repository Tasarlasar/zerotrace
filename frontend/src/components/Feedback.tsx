import { ReactNode, useState } from 'react'
import { ApiError } from '../api/client'

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  const e = error as ApiError
  return <div className="error" role="alert">{e.message}{e.code ? ` (${e.code})` : ''}</div>
}

/** Run an action, show any API refusal inline, then refresh. */
export function useAction(after: () => void) {
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
      after()
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }
  return { run, error, busy }
}

export function Card({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="card">
      <header><h3>{title}</h3>{right}</header>
      {children}
    </section>
  )
}
