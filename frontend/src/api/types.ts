export interface ScopeCounts { confirmed: number; potential: number; unverified: number }

export interface IncidentSummary {
  id: string
  title: string
  status: string
  novel: boolean
  risk: number | null
  band: string | null
  uncertainty: number | null
  uncertainty_label: string | null
  sort_key: number | null
  n_complaints: number
  n_pending_batch: number
  first_complaint_at: string | null
  last_complaint_at: string | null
  scope: { batch: ScopeCounts; customer: ScopeCounts }
  pending_approvals: number
}

export interface IncidentDetail extends IncidentSummary {
  risk_detail: { factors: Record<string, number>; contributions: Record<string, number>; override: string | null } | null
  uncertainty_detail: { terms: Record<string, number>; contributions: Record<string, number>; gaps: { kind: string; complaint: string | null; why: string }[] } | null
  units: ScopeCounts | null
  trend_note: string | null
  allowed_transitions: { to: string; permission: string }[]
}

export interface Candidate { batch_id: string; batch_code: string; product: string; status: string; score: number | null; probability: number; method: string }
export interface BatchInfo { confirmed_batches: string[]; candidates: Candidate[]; needs_human_confirmation: boolean }

export interface Member {
  id: string
  source_id: string
  received_at: string
  text: string
  product: string | null
  customer: { ref: string; name?: string } | null
  membership: string
  link_score: number | null
  novel: boolean
  safety_flag: boolean
  reported_batch_text: string | null
  labels: { label: string; confidence: number | null; source: string; primary: boolean }[]
  batch: BatchInfo
}

export interface Term { term: string; value: number; weight: number; contribution: number; shared?: string[]; note?: string }
export interface PairLink { a: string; b: string; score: number; kind: string; summary: string; terms: Term[] }

export interface AlertItem { id: string; kind: string; severity: string; message: string; incident_id: string | null; created_at: string; acknowledged_by: string | null }
export interface ApprovalTask { id: string; kind: string; status: string; incident_id: string | null; summary: string; urgent: boolean; assigned_role: string; payload: Record<string, unknown> | null }
