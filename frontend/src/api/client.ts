// Thin typed client for /api/v1. The token lives in sessionStorage and is sent as a Bearer header.
const BASE = '/api/v1'

export interface Session {
  token: string
  username: string
  role: string
  permissions: string[]
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details: Record<string, unknown> = {}) {
    super(message)
  }
}

export function getSession(): Session | null {
  const raw = sessionStorage.getItem('zt_session')
  return raw ? (JSON.parse(raw) as Session) : null
}

export function setSession(s: Session | null) {
  if (s) sessionStorage.setItem('zt_session', JSON.stringify(s))
  else sessionStorage.removeItem('zt_session')
}

export async function api<T>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const s = getSession()
  const res = await fetch(BASE + path, {
    method: opts.method ?? (opts.body !== undefined ? 'POST' : 'GET'),
    headers: { 'content-type': 'application/json', ...(s ? { authorization: `Bearer ${s.token}` } : {}) },
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  })
  const text = await res.text()
  const data = text ? JSON.parse(text) : null
  if (!res.ok) {
    const e = data?.error ?? {}
    if (res.status === 401 && path !== '/auth/login') {
      setSession(null)
      window.location.assign('/login')
    }
    throw new ApiError(res.status, e.code ?? 'error', e.message ?? res.statusText, e.details ?? {})
  }
  return data as T
}

export const can = (s: Session | null, perm: string) => !!s && s.permissions.includes(perm)
