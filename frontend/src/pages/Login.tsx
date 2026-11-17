import { FormEvent, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Session, api, setSession } from '../api/client'
import { ErrorNote } from '../components/Feedback'

const DEMO = ['qm', 'qi', 'ps', 'csa', 'exec', 'da']

export default function Login() {
  const [username, setUsername] = useState('qm')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<unknown>(null)
  const nav = useNavigate()
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    try {
      const r = await api<Session>('/auth/login', { body: { username, password } })
      setSession(r)
      nav('/')
    } catch (err) {
      setError(err)
    }
  }
  return (
    <main className="login">
      <form onSubmit={submit} className="card">
        <h1>ZeroTrace</h1>
        <p className="muted">Complaint-to-batch traceability and guided investigation.</p>
        <label>User
          <select value={username} onChange={(e) => setUsername(e.target.value)}>
            {DEMO.map((u) => <option key={u}>{u}</option>)}
          </select>
        </label>
        <label>Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        </label>
        <ErrorNote error={error} />
        <button type="submit">Sign in</button>
        <p className="muted">Demo accounts: qm (quality manager), qi (quality inspector), ps (production supervisor),
          csa (customer service), exec, da (data admin).</p>
      </form>
    </main>
  )
}
