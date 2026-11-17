"""Batch resolution for complaints (TRD 5.4, FR-033; hard gates H1 and H4).

* A customer-stated batch that matches exactly one batch of the complaint's own product is
  recorded with method 'reported_exact' (deterministic, traceable to the complaint text).
* Otherwise up to 5 delivery-based candidates are ranked and stored as status 'candidate'.
  Nothing here ever chooses one: `confirm_batch_link` is the only function that writes
  status 'confirmed', and it needs a human in role QI, QM or CSA.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.ingestion.normalise import normalise_batch_code
from zerotrace.models import (
    Batch,
    Complaint,
    ComplaintBatchLink,
    Delivery,
    DeliveryLine,
    _now,
)
from zerotrace.nlp.extract_ids import extract_identifiers

CONFIRM_ROLES = {"QI", "QM", "CSA"}
RECENCY_SCALE_DAYS = 30.0


class BatchResolver:
    """Resolve a reported batch text within one product (never across products)."""

    def __init__(self, session: Session):
        self.map: dict[tuple[str, str], str] = {}
        by_code: dict[str, list[str]] = {}
        for bid, pid, code in session.execute(select(Batch.id, Batch.product_id, Batch.batch_code)):
            self.map[(pid, code)] = bid
            by_code.setdefault(code, []).append(pid)
        self.products_for_code = by_code

    def resolve(self, product_id: str | None, text: str | None) -> tuple[str, str | None, str | None]:
        """Return (state, batch_id, normalised): state in none | exact | unresolved."""
        norm = normalise_batch_code(text)
        if norm is None:
            return "none", None, None
        if product_id is None:
            return "unresolved", None, norm
        bid = self.map.get((product_id, norm))
        return ("exact", bid, norm) if bid else ("unresolved", None, norm)


def _link(session: Session, complaint: Complaint, batch_id: str, status: str, method: str,
          score: float | None, alternatives: list | None, evidence: dict) -> ComplaintBatchLink:
    link = session.scalars(select(ComplaintBatchLink).where(
        ComplaintBatchLink.complaint_id == complaint.id,
        ComplaintBatchLink.batch_id == batch_id)).first()
    if link is None:
        link = ComplaintBatchLink(complaint_id=complaint.id, batch_id=batch_id, status=status,
                                  method=method, score=score, alternatives=alternatives,
                                  evidence=evidence)
        session.add(link)
    elif link.status != "confirmed":      # never overwrite a human decision
        link.method, link.score, link.alternatives, link.evidence = method, score, alternatives, evidence
    return link


def record_reported_link(session: Session, complaint: Complaint, batch_id: str, norm: str) -> None:
    _link(session, complaint, batch_id, "candidate", "reported_exact", 1.0, [],
          {"complaint": complaint.source_id, "reported_text": complaint.reported_batch_text,
           "normalised": norm, "basis": [f"complaint:{complaint.id}"]})


def firm_batch_ids(session: Session, complaint_id: str) -> list[str]:
    """Batches stated exactly by the customer or confirmed by a human; rejected links excluded."""
    rows = session.scalars(select(ComplaintBatchLink).where(
        ComplaintBatchLink.complaint_id == complaint_id,
        ComplaintBatchLink.status != "rejected"))
    return [r.batch_id for r in rows if r.status == "confirmed" or r.method == "reported_exact"]


def candidate_links(session: Session, complaint_id: str) -> list[ComplaintBatchLink]:
    rows = session.scalars(select(ComplaintBatchLink).where(
        ComplaintBatchLink.complaint_id == complaint_id,
        ComplaintBatchLink.status == "candidate",
        ComplaintBatchLink.method != "reported_exact"))
    return sorted(rows, key=lambda r: -(r.score or 0))


@dataclass
class Candidate:
    batch_id: str
    batch_code: str
    score: float
    terms: dict
    delivery_refs: list[str]
    basis: list[str]


def rank_candidates(session: Session, complaint: Complaint, cfg: dict,
                    incident_batch_ids: set[str] | None = None) -> list[Candidate]:
    """Rank delivery-based candidate batches. Returns [] when the candidate set is empty."""
    if complaint.customer_id is None or complaint.product_id is None:
        return []
    window = timedelta(days=cfg["candidate_window_days"])
    rows = session.execute(
        select(DeliveryLine, Delivery, Batch)
        .join(Delivery, DeliveryLine.delivery_id == Delivery.id)
        .join(Batch, DeliveryLine.batch_id == Batch.id)
        .where(Delivery.customer_id == complaint.customer_id,
               Batch.product_id == complaint.product_id,
               Delivery.ship_date <= complaint.received_at,
               Delivery.ship_date >= complaint.received_at - window)).all()
    if not rows:
        return []
    other_firm: set[str] = set()
    for (cid,) in session.execute(select(Complaint.id).where(
            Complaint.customer_id == complaint.customer_id, Complaint.id != complaint.id)):
        other_firm.update(firm_batch_ids(session, cid))
    stated = extract_identifiers(complaint.raw_text).get("quantity", [])
    stated_qty = int(stated[0]["normalised"]) if stated else None
    w = cfg["candidate_weights"]
    by_batch: dict[str, dict] = {}
    for dl, d, b in rows:
        e = by_batch.setdefault(b.id, {"batch": b, "qty": 0, "lines": [], "refs": [], "latest": d.ship_date})
        e["qty"] += dl.qty or 0
        e["lines"].append(dl.id)
        e["refs"].append(d.delivery_ref)
        e["latest"] = max(e["latest"], d.ship_date)
    out: list[Candidate] = []
    reported = normalise_batch_code(complaint.reported_batch_text)
    for bid, e in by_batch.items():
        days = (complaint.received_at - e["latest"]).total_seconds() / 86400
        recency = math.exp(-max(days, 0) / RECENCY_SCALE_DAYS)
        qty_ok = 1.0 if (stated_qty is None or stated_qty <= e["qty"]) else 0.2
        hist = 1.0 if bid in other_firm else 0.0
        overlap = 1.0 if incident_batch_ids and bid in incident_batch_ids else 0.0
        score = (w["recency"] * recency + w["quantity"] * qty_ok
                 + w["customer_history"] * hist + w["incident_overlap"] * overlap)
        terms = {"recency": round(recency, 4), "days_before_complaint": round(days, 2),
                 "quantity_plausibility": qty_ok, "customer_other_complaint_batch": hist,
                 "incident_batch_overlap": overlap, "weights": dict(w)}
        if reported:
            sim = fuzz.ratio(reported, e["batch"].batch_code) / 100
            terms["reported_text_similarity"] = round(sim, 3)
        out.append(Candidate(bid, e["batch"].batch_code, round(score, 6), terms,
                             sorted(set(e["refs"])),
                             [f"delivery_line:{x}" for x in e["lines"]] + [f"batch:{bid}"]))
    out.sort(key=lambda c: (-c.score, -c.terms["recency"], c.batch_code))
    return out[: cfg["candidate_max"]]


def store_candidates(session: Session, complaint: Complaint, cands: list[Candidate]) -> None:
    """Persist ranked candidates as unconfirmed links (H1, H4: method, score, alternatives)."""
    existing = candidate_links(session, complaint.id)
    keep = {c.batch_id for c in cands}
    for old in existing:
        if old.batch_id not in keep and old.status == "candidate" and old.method == "delivery_match":
            session.delete(old)
    session.flush()
    for rank, c in enumerate(cands, start=1):
        alts = [{"batch_id": o.batch_id, "batch_code": o.batch_code, "score": o.score}
                for o in cands if o.batch_id != c.batch_id]
        _link(session, complaint, c.batch_id, "candidate", "delivery_match", c.score, alts,
              {"rank": rank, "terms": c.terms, "deliveries": c.delivery_refs, "basis": c.basis,
               "auto_selected": False})
    session.flush()


def candidate_probabilities(links: list[ComplaintBatchLink]) -> dict[str, float]:
    total = sum(max(x.score or 0, 0) for x in links)
    if total <= 0:
        return {}
    return {x.batch_id: max(x.score or 0, 0) / total for x in links}


def confirm_batch_link(session: Session, complaint_id: str, batch_id: str, actor: str,
                       actor_role: str, reason: str) -> ComplaintBatchLink:
    """The only function that writes status 'confirmed'. A human QI, QM or CSA must call it
    with a reason; the decision is audited (FR-033, TRD 5.4 step 4)."""
    if actor_role not in CONFIRM_ROLES:
        raise PermissionDenied(f"role {actor_role} cannot confirm a batch link")
    if not actor or not reason or not reason.strip():
        raise ValidationFailed("a confirming person and a reason are required")
    link = session.scalars(select(ComplaintBatchLink).where(
        ComplaintBatchLink.complaint_id == complaint_id,
        ComplaintBatchLink.batch_id == batch_id)).first()
    if link is None:
        raise ValidationFailed("batch is not a candidate for this complaint; nothing to confirm")
    before = {"status": link.status, "decided_by": link.decided_by}
    link.status, link.decided_by, link.decided_at, link.decision_reason = (
        "confirmed", actor, _now(), reason)
    for other in session.scalars(select(ComplaintBatchLink).where(
            ComplaintBatchLink.complaint_id == complaint_id,
            ComplaintBatchLink.batch_id != batch_id, ComplaintBatchLink.status == "candidate",
            ComplaintBatchLink.method != "reported_exact")):
        other.status, other.decided_by, other.decided_at, other.decision_reason = (
            "rejected", actor, _now(), f"another batch confirmed: {reason}")
    audit.record(session, actor, "batch_link.confirm", f"complaint:{complaint_id}", before,
                 {"batch_id": batch_id, "status": "confirmed", "reason": reason, "role": actor_role})
    session.flush()
    return link


def mark_cannot_determine(session: Session, complaint_id: str, actor: str, actor_role: str,
                          reason: str) -> None:
    """Human decision 'cannot determine': candidates stay unconfirmed, the gap stays open."""
    if actor_role not in CONFIRM_ROLES:
        raise PermissionDenied(f"role {actor_role} cannot decide a batch link")
    if not reason or not reason.strip():
        raise ValidationFailed("a reason is required")
    c = session.get(Complaint, complaint_id)
    before = {"status": c.status}
    c.status = "batch_undetermined"
    audit.record(session, actor, "batch_link.cannot_determine", f"complaint:{complaint_id}", before,
                 {"status": c.status, "reason": reason})
