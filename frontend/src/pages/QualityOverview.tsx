import { useEffect, useState } from 'react'
import { Bar, CartesianGrid, ComposedChart, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../api/client'
import { Card } from '../components/Feedback'

interface Bar_ { key: string; count: number; cumulative_share: number }
interface Pareto { total: number; db_total: number; reconciles: boolean; items_to_reach_80pct: number | null; bars: Bar_[]; from: string; to: string }
interface Trend { series: { period: string; count: number; units: number | null; rate_per_million: number | null }[]; total: number }
interface Chronic { rule: { min_complaints: number; min_batches: number; months: number }; total_found: number; items: { product: string; category: string; complaints: number; distinct_batches: number; first: string; last: string }[] }
interface Kpi { id: string; name: string; direction: string; formula: string; period: string; value: number | null; unit: string; numerator: number | null; denominator: number | null; caveat: string | null }

export default function QualityOverview() {
  const [dim, setDim] = useState('category')
  const [pareto, setPareto] = useState<Pareto | null>(null)
  const [trend, setTrend] = useState<Trend | null>(null)
  const [chronic, setChronic] = useState<Chronic | null>(null)
  const [kpis, setKpis] = useState<{ period: string; kpis: Kpi[]; note: string } | null>(null)
  useEffect(() => { api<Pareto>(`/analytics/pareto?dimension=${dim}`).then(setPareto) }, [dim])
  useEffect(() => {
    api<Trend>('/analytics/trends').then(setTrend)
    api<Chronic>('/analytics/chronic').then(setChronic)
    api<{ period: string; kpis: Kpi[]; note: string }>('/kpis').then(setKpis)
  }, [])
  const bars = (pareto?.bars ?? []).slice(0, 12).map((b) => ({ ...b, cum: Math.round(b.cumulative_share * 100) }))
  const series = (trend?.series ?? []).slice(-60)
  const k17 = kpis?.kpis.find((k) => k.id === 'K17')
  return (
    <div>
      <h1>Quality overview</h1>
      <p className="muted">History is for context. New incidents are handled in the command centre.</p>
      <div className="cols">
        <Card title="Pareto of complaints" right={
          <label className="inline">By <select value={dim} onChange={(e) => setDim(e.target.value)}><option value="category">category</option><option value="product">product</option><option value="customer">customer</option></select></label>}>
          {pareto && (
            <>
              <p className="muted">{pareto.total.toLocaleString()} complaints, all dates up to {pareto.to?.slice(0, 10)}. Database count {pareto.db_total.toLocaleString()}: {pareto.reconciles ? 'reconciles' : 'DOES NOT RECONCILE'}.{pareto.items_to_reach_80pct ? ` ${pareto.items_to_reach_80pct} items make up 80%.` : ''}</p>
              <div style={{ width: '100%', height: 300 }} role="img" aria-label="Pareto chart">
                <ResponsiveContainer>
                  <ComposedChart data={bars} margin={{ top: 8, right: 16, left: 0, bottom: 40 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="key" angle={-30} textAnchor="end" interval={0} height={70} fontSize={11} />
                    <YAxis yAxisId="l" />
                    <YAxis yAxisId="r" orientation="right" domain={[0, 100]} unit="%" />
                    <Tooltip />
                    <Legend verticalAlign="top" />
                    <Bar yAxisId="l" dataKey="count" name="Complaints" fill="#1f5f99" isAnimationActive={false} />
                    <Line yAxisId="r" dataKey="cum" name="Cumulative %" stroke="#b04a00" dot isAnimationActive={false} />
                    <ReferenceLine yAxisId="r" y={80} stroke="#555" strokeDasharray="4 4" label="80%" />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </>
          )}
        </Card>
        <Card title="Monthly trend">
          {trend && (
            <>
              <p className="muted">Counts per month. Rate per million units is shown where units shipped are known.</p>
              <div style={{ width: '100%', height: 300 }} role="img" aria-label="Monthly complaint trend">
                <ResponsiveContainer>
                  <LineChart data={series} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="period" fontSize={11} minTickGap={24} />
                    <YAxis yAxisId="l" />
                    <YAxis yAxisId="r" orientation="right" />
                    <Tooltip />
                    <Legend verticalAlign="top" />
                    <Line yAxisId="l" dataKey="count" name="Complaints" stroke="#1f5f99" dot={false} isAnimationActive={false} />
                    <Line yAxisId="r" dataKey="rate_per_million" name="Per million units" stroke="#b04a00" dot={false} isAnimationActive={false} connectNulls />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </>
          )}
        </Card>
      </div>
      <Card title="Recurring issues (chronic list)">
        {chronic && (
          <>
            <p className="muted">Rule: at least {chronic.rule.min_complaints} complaints in {chronic.rule.months} months across at least {chronic.rule.min_batches} batches, same product and category. {chronic.total_found} found; top {chronic.items.length} shown.</p>
            <table className="grid small" aria-label="Recurring issues">
              <thead><tr><th>Product</th><th>Category</th><th>Complaints</th><th>Batches</th><th>First</th><th>Last</th></tr></thead>
              <tbody>{chronic.items.map((c, i) => <tr key={i}><td>{c.product}</td><td>{c.category.replace(/_/g, ' ')}</td><td>{c.complaints}</td><td>{c.distinct_batches}</td><td>{c.first.slice(0, 10)}</td><td>{c.last.slice(0, 10)}</td></tr>)}</tbody>
            </table>
          </>
        )}
      </Card>
      <Card title="Measures towards zero complaints">
        {kpis && (
          <>
            <p className="muted">Period for rates: {kpis.period}. {kpis.note}</p>
            <div className="kpis">
              {kpis.kpis.map((k) => (
                <div key={k.id} className="kpi">
                  <div className="muted">{k.id} · {k.direction === 'down' ? 'lower is better' : 'higher is better'}</div>
                  <div className="kpi-name">{k.name}</div>
                  <div className="kpi-value" data-testid={`kpi-${k.id}`}>{k.value === null ? 'no data' : `${k.value.toLocaleString()} ${k.unit}`}</div>
                  <div className="muted">{k.numerator ?? '-'} / {k.denominator ?? '-'}</div>
                  <details><summary>Formula</summary><div>{k.formula}</div><div className="muted">{k.period}</div>{k.caveat && <div className="warn">{k.caveat}</div>}</details>
                </div>
              ))}
            </div>
            {k17 && <p className="muted">Data completeness: mean quality score {k17.value}; {k17.numerator} of {k17.denominator} complaints state a batch.</p>}
          </>
        )}
      </Card>
    </div>
  )
}
