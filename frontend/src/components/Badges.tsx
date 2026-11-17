export function BandBadge({ band }: { band: string | null }) {
  const b = band ?? 'n/a'
  return <span className={`badge band-${b.toLowerCase()}`}>{b}</span>
}

export function StatusBadge({ status }: { status: string }) {
  return <span className="badge status">{status.replace(/_/g, ' ')}</span>
}

export function ImpactBadge({ status }: { status: string }) {
  return <span className={`badge impact-${status}`}>{status}</span>
}

/** Risk and uncertainty are always shown as two separate numbers, never folded into one score. */
export function RiskUncertainty({ risk, band, uncertainty, label }: {
  risk: number | null; band: string | null; uncertainty: number | null; label?: string | null
}) {
  return (
    <div className="risk-u">
      <div>
        <span className="muted">Risk</span>{' '}
        <strong data-testid="risk-value">{risk === null ? 'n/a' : risk.toFixed(1)}</strong> <BandBadge band={band} />
      </div>
      <div>
        <span className="muted">Uncertainty</span>{' '}
        <strong data-testid="uncertainty-value">{uncertainty === null ? 'n/a' : uncertainty.toFixed(2)}</strong>{' '}
        {label ? <span className="badge status">{label}</span> : null}
      </div>
    </div>
  )
}

export function Counts({ c }: { c: { confirmed: number; potential: number; unverified: number } }) {
  return (
    <span className="counts">
      <span className="badge impact-confirmed" title="confirmed">{c.confirmed}</span>
      <span className="badge impact-potential" title="potential">{c.potential}</span>
      <span className="badge impact-unverified" title="unverified">{c.unverified}</span>
    </span>
  )
}

export function fmtDate(s: string | null | undefined) {
  return s ? s.replace('T', ' ').slice(0, 16) : '-'
}
