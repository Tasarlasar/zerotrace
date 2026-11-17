"""Product, line and supplier risk ranking (FR-074), kept to counts a reader can check.
Score is a visible weighted sum, not a model:
  product  = complaints in the last 12 months + 10 per chronic product-category pair + 25 per live incident
  line     = 25 per live incident with a scoped run on the line + 50 per verified cause on that line
  supplier = 25 per live incident with a scoped material lot from the supplier
A live incident is any incident that is not dismissed. Each row lists the counts behind the score.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.analytics.pareto import chronic, data_end
from zerotrace.investigation import state as sm
from zerotrace.models import (
    Complaint,
    Incident,
    IncidentComplaint,
    IncidentScope,
    Line,
    MaterialLot,
    Product,
    ProductionRun,
    Supplier,
)

WEIGHTS = {"complaint": 1, "chronic_pair": 10, "incident": 25, "verified_cause": 50}
def _live_incidents(session: Session) -> list[Incident]:
    return list(session.scalars(select(Incident).where(Incident.status != "dismissed")))
def _product_rows(session: Session, live: list[Incident], end) -> list[dict]:
    if end is None:
        return []
    since = end - timedelta(days=365)
    code = {p.id: p.code for p in session.scalars(select(Product))}
    n12: Counter = Counter()
    for pid in session.scalars(select(Complaint.product_id).where(
            Complaint.received_at >= since, Complaint.received_at <= end, Complaint.product_id.is_not(None))):
        n12[code.get(pid, pid)] += 1
    pairs = Counter(c["product"] for c in chronic(session, end=end, limit=100000)["items"])
    inc_by_product: dict[str, set[str]] = defaultdict(set)
    live_ids = {i.id for i in live}
    for iid, pid in session.execute(
            select(IncidentComplaint.incident_id, Complaint.product_id)
            .join(Complaint, Complaint.id == IncidentComplaint.complaint_id)
            .where(IncidentComplaint.membership == "member", Complaint.product_id.is_not(None))):
        if iid in live_ids:
            inc_by_product[code.get(pid, pid)].add(iid)
    rows = []
    for p in set(n12) | set(pairs) | set(inc_by_product):
        c, k, i = n12[p], pairs[p], len(inc_by_product[p])
        rows.append({"name": p, "score": c * WEIGHTS["complaint"] + k * WEIGHTS["chronic_pair"] + i * WEIGHTS["incident"],
                     "complaints_12m": c, "chronic_pairs": k, "live_incidents": i})
    return rows
def _line_rows(session: Session, live: list[Incident]) -> list[dict]:
    line_of = {r.id: r.line_id for r in session.scalars(select(ProductionRun)) if r.line_id}
    name = {li.id: li.code for li in session.scalars(select(Line))}
    live_ids = {i.id for i in live}
    inc_by_line: dict[str, set[str]] = defaultdict(set)
    for s in session.scalars(select(IncidentScope).where(IncidentScope.entity_type == "production_run")):
        if s.incident_id in live_ids and s.entity_id in line_of:
            inc_by_line[name.get(line_of[s.entity_id], line_of[s.entity_id])].add(s.incident_id)
    rows = []
    for ln, ids in inc_by_line.items():
        verified = sum(1 for i in ids if sm.verified_hypotheses(session, i))
        rows.append({"name": ln, "score": len(ids) * WEIGHTS["incident"] + verified * WEIGHTS["verified_cause"],
                     "live_incidents": len(ids), "verified_causes": verified})
    return rows
def _supplier_rows(session: Session, live: list[Incident]) -> list[dict]:
    sup_of = {m.id: m.supplier_id for m in session.scalars(select(MaterialLot))}
    name = {s.id: s.code for s in session.scalars(select(Supplier))}
    live_ids = {i.id for i in live}
    inc_by_sup: dict[str, set[str]] = defaultdict(set)
    for s in session.scalars(select(IncidentScope).where(IncidentScope.entity_type == "material_lot")):
        if s.incident_id in live_ids and s.entity_id in sup_of:
            inc_by_sup[name.get(sup_of[s.entity_id], sup_of[s.entity_id])].add(s.incident_id)
    return [{"name": sp, "score": len(ids) * WEIGHTS["incident"], "live_incidents": len(ids)}
            for sp, ids in inc_by_sup.items()]
def risk_ranking(session: Session, limit: int = 10) -> dict:
    live = _live_incidents(session)
    out = {"weights": WEIGHTS, "window_to": data_end(session),
           "rule": "score is the weighted sum of the counts shown in each row; no model is involved",
           "products": _product_rows(session, live, data_end(session)),
           "lines": _line_rows(session, live), "suppliers": _supplier_rows(session, live)}
    for k in ("products", "lines", "suppliers"):
        out[k] = sorted(out[k], key=lambda r: (-r["score"], r["name"]))[:limit]
    return out
