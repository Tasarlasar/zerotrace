"""Hypotheses, evidence and the verification gate (TRD 8.4, FR-042, FR-043, FR-045, FR-047; gate H3).

* A hypothesis is a claim. Verified is a separate state only a QM can set, and only with at least one
  high-weight, source-referenced, independent supporting evidence item and no unresolved
  high-weight contradiction.
* Evidence must carry a source reference. A reference of the form `table:id` for a table held in
  this database must resolve to a real record, so a reference cannot be invented.
* The system never writes evidence results or a Verified state. Evidence a person attaches from a
  stored record (for example the capper log) is entered under that person's name.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.investigation import state as sm
from zerotrace.investigation.check_library import active_templates, effective_yield
from zerotrace.models import (
    Batch,
    Complaint,
    Delivery,
    Evidence,
    EvidenceLink,
    Hypothesis,
    Incident,
    MaterialLot,
    ProductionRun,
    QualityTest,
    Supplier,
    SupplierChange,
)

WEIGHTS = {"low": 1, "medium": 2, "high": 3}
SOURCE_KINDS = ("complaint", "supplier_change_notice", "lab_report", "process_log",
                "maintenance_record", "audit_report", "inspection", "customer_sample", "other")
HUMAN_STATES = ("proposed", "investigating", "supported", "refuted")

# table prefix -> (model, columns tried in order)
_REF_TABLES = {
    "complaint": (Complaint, ("id", "source_id")),
    "batch": (Batch, ("id",)),
    "material_lot": (MaterialLot, ("id", "lot_code")),
    "production_run": (ProductionRun, ("id", "run_ref")),
    "supplier": (Supplier, ("id", "code")),
    "supplier_change": (SupplierChange, ("id", "notice_ref")),
    "quality_test": (QualityTest, ("id",)),
    "delivery": (Delivery, ("id", "delivery_ref")),
}


def resolve_ref(session: Session, source_ref: str) -> bool:
    """True when `source_ref` is `table:id` for a table held here and the record exists.
    Raises ValidationFailed when the table is known and the record is not found. Other references
    (a lab report number, a document) return False: stored as stated, flagged unresolved."""
    ref = (source_ref or "").strip()
    if ":" not in ref:
        return False
    table, _, key = ref.partition(":")
    spec = _REF_TABLES.get(table.strip().lower())
    if spec is None:
        return False
    model, cols = spec
    for col in cols:
        if session.scalars(select(model).where(getattr(model, col) == key.strip())).first():
            return True
    raise ValidationFailed(f"source_ref {ref!r} does not match any {table} record",
                           {"source_ref": ref})


def _hyp(session: Session, hypothesis_id: str) -> Hypothesis:
    h = session.get(Hypothesis, hypothesis_id)
    if h is None:
        raise ValidationFailed("unknown hypothesis")
    return h


# ----------------------------------------------------------------- create
def create_hypothesis(session: Session, incident_id: str, statement: str, domain: str | None,
                      actor: str, role: str) -> Hypothesis:
    rbac.assert_permitted(role, "hypothesis.write")
    if not statement.strip():
        raise ValidationFailed("a hypothesis needs a statement")
    h = Hypothesis(incident_id=incident_id, statement=statement, domain=domain, state="proposed",
                   created_by=actor, source_system="zerotrace")
    session.add(h)
    audit.record(session, actor, "hypothesis.create", f"incident:{incident_id}", None,
                 {"statement": statement, "domain": domain})
    session.flush()
    return h


def seed_system_hypothesis(session: Session, incident_id: str, statement: str, domain: str) -> Hypothesis:
    """The check engine proposes competing hypotheses in state `proposed`. It can do nothing else."""
    existing = session.scalars(select(Hypothesis).where(
        Hypothesis.incident_id == incident_id, Hypothesis.domain == domain,
        Hypothesis.created_by == "system")).first()
    if existing:
        return existing
    h = Hypothesis(incident_id=incident_id, statement=statement, domain=domain, state="proposed",
                   created_by="system", source_system="zerotrace")
    session.add(h)
    audit.record(session, "system", "hypothesis.seed", f"incident:{incident_id}", None,
                 {"statement": statement, "domain": domain})
    session.flush()
    return h


# ----------------------------------------------------------------- evidence
def add_evidence(session: Session, incident_id: str, source_ref: str, description: str,
                 weight: str, source_kind: str, actor: str, role: str,
                 observed_value: str | None = None, observed_at: datetime | None = None,
                 data: dict | None = None) -> Evidence:
    rbac.assert_permitted(role, "evidence.write")
    if not (source_ref and source_ref.strip()):
        raise ValidationFailed("evidence needs a source reference")
    if weight not in WEIGHTS:
        raise ValidationFailed(f"weight must be one of {sorted(WEIGHTS)}")
    if source_kind not in SOURCE_KINDS:
        raise ValidationFailed(f"source_kind must be one of {list(SOURCE_KINDS)}")
    if session.get(Incident, incident_id) is None:
        raise ValidationFailed("unknown incident")
    resolved = resolve_ref(session, source_ref)
    ev = Evidence(incident_id=incident_id, source_ref=source_ref.strip(), description=description,
                  weight=weight, source_kind=source_kind, observed_value=observed_value,
                  observed_at=observed_at, added_by=actor, ref_resolved=resolved, data=data,
                  source_system="zerotrace")
    session.add(ev)
    audit.record(session, actor, "evidence.add", f"incident:{incident_id}", None,
                 {"source_ref": ev.source_ref, "kind": source_kind, "weight": weight,
                  "ref_resolved": resolved})
    session.flush()
    return ev


def link_evidence(session: Session, hypothesis_id: str, evidence_id: str, direction: str,
                  actor: str, role: str, weight: str | None = None, note: str | None = None) -> EvidenceLink:
    rbac.assert_permitted(role, "hypothesis.write")
    if direction not in ("supports", "contradicts"):
        raise ValidationFailed("direction must be supports or contradicts")
    h, ev = _hyp(session, hypothesis_id), session.get(Evidence, evidence_id)
    if ev is None or ev.incident_id != h.incident_id:
        raise ValidationFailed("evidence must belong to the same incident as the hypothesis")
    w = weight or ev.weight
    if w not in WEIGHTS:
        raise ValidationFailed(f"weight must be one of {sorted(WEIGHTS)}")
    if session.scalars(select(EvidenceLink.id).where(
            EvidenceLink.hypothesis_id == h.id, EvidenceLink.evidence_id == ev.id)).first():
        raise ValidationFailed("this evidence is already linked to the hypothesis")
    lk = EvidenceLink(hypothesis_id=h.id, evidence_id=ev.id, direction=direction, weight=w,
                      note=note, added_by=actor, source_system="zerotrace")
    session.add(lk)
    if h.state == "proposed":
        h.state = "investigating"
    audit.record(session, actor, "evidence.link", f"hypothesis:{h.id}", None,
                 {"evidence": ev.id, "direction": direction, "weight": w})
    session.flush()
    return lk


def resolve_contradiction(session: Session, link_id: str, actor: str, role: str, note: str) -> EvidenceLink:
    rbac.assert_permitted(role, "hypothesis.write")
    lk = session.get(EvidenceLink, link_id)
    if lk is None or lk.direction != "contradicts":
        raise ValidationFailed("not a contradicting evidence link")
    if not note.strip():
        raise ValidationFailed("explain why the contradiction no longer applies")
    lk.resolved, lk.resolution_note, lk.resolved_by = True, note, actor
    audit.record(session, actor, "evidence.contradiction_resolved", f"evidence_link:{lk.id}", None,
                 {"note": note})
    return lk


# ----------------------------------------------------------------- scoring and ranking
def _domain_prior(session: Session, domain: str | None) -> float:
    ts = [t for t in active_templates(session) if t.domain == domain]
    return round(sum(effective_yield(t) for t in ts) / len(ts), 4) if ts else 0.0


def evidence_score(session: Session, hypothesis_id: str) -> dict:
    """supporting weight - contradicting weight + historical prior. Every term is returned."""
    h = _hyp(session, hypothesis_id)
    sup = con = n_sup = n_con = 0
    for lk in session.scalars(select(EvidenceLink).where(EvidenceLink.hypothesis_id == h.id)):
        if lk.direction == "supports":
            sup += WEIGHTS[lk.weight]
            n_sup += 1
        else:
            con += WEIGHTS[lk.weight]
            n_con += 1
    prior = _domain_prior(session, h.domain)
    return {"hypothesis_id": h.id, "supporting": sup, "contradicting": con, "prior": prior,
            "score": round(sup - con + prior, 4), "n_supporting": n_sup, "n_contradicting": n_con,
            "formula": "supporting - contradicting + prior"}


def rank_hypotheses(session: Session, incident_id: str) -> list[dict]:
    rows = []
    for h in session.scalars(select(Hypothesis).where(Hypothesis.incident_id == incident_id)):
        sc = evidence_score(session, h.id)
        rows.append({**sc, "domain": h.domain, "state": h.state, "statement": h.statement})
    return sorted(rows, key=lambda r: (r["state"] == "refuted", -r["score"], r["domain"] or "",
                                       r["hypothesis_id"]))


# ----------------------------------------------------------------- state changes
def set_state(session: Session, hypothesis_id: str, new_state: str, actor: str, role: str,
              reason: str) -> Hypothesis:
    rbac.assert_permitted(role, "hypothesis.write")
    if new_state == "verified":
        raise PermissionDenied("Verified is set only by verify_hypothesis (QM, with evidence)")
    if new_state not in HUMAN_STATES:
        raise ValidationFailed(f"state must be one of {list(HUMAN_STATES)}")
    h = _hyp(session, hypothesis_id)
    if h.state == "verified":
        raise ValidationFailed("a verified hypothesis cannot be changed here")
    before = h.state
    h.state = new_state
    if new_state == "refuted":
        h.proposed_cause = False
    audit.record(session, actor, "hypothesis.state", f"hypothesis:{h.id}", {"state": before},
                 {"state": new_state, "reason": reason})
    return h


def propose_cause(session: Session, hypothesis_id: str, actor: str, role: str, reason: str) -> Hypothesis:
    """A QI puts a hypothesis forward as the cause. It stays a proposal until a QM verifies it."""
    rbac.assert_permitted(role, "incident.write")
    h = _hyp(session, hypothesis_id)
    if h.state not in ("investigating", "supported"):
        raise ValidationFailed("only a hypothesis under test or supported can be proposed as the cause")
    h.proposed_cause = True
    audit.record(session, actor, "hypothesis.propose_cause", f"hypothesis:{h.id}", None,
                 {"reason": reason})
    inc = session.get(Incident, h.incident_id)
    if inc.status in ("investigating", "containment"):
        sm.transition(session, h.incident_id, "cause_proposed", actor, role, reason)
    return h


def verify_hypothesis(session: Session, hypothesis_id: str, actor: str, role: str,
                      rationale: str) -> Hypothesis:
    """The only path to Verified. QM only. See module docstring for the conditions."""
    rbac.assert_permitted(role, "hypothesis.verify")
    h = _hyp(session, hypothesis_id)
    inc = session.get(Incident, h.incident_id)
    if not rationale or not rationale.strip():
        raise ValidationFailed("a rationale is required to verify a cause")
    if not h.proposed_cause or inc.status != "cause_proposed":
        raise ValidationFailed("the cause must be proposed first (incident state cause_proposed)",
                               {"incident_status": inc.status})
    good = sm.qualifying_evidence(session, h.id)
    if not good:
        raise ValidationFailed(
            "needs at least one high-weight, source-referenced supporting evidence item that is "
            "independent of the complaints", {"qualifying": 0})
    open_con = sm.unresolved_high_contradictions(session, h.id)
    if open_con:
        raise ValidationFailed("an unresolved high-weight contradiction remains",
                               {"links": [c.id for c in open_con]})
    for lk in good:
        session.get(Evidence, lk.evidence_id).reviewed_by = actor
    h.state, h.verified_by, h.verified_at = "verified", actor, datetime.now().replace(microsecond=0)
    h.verification_rationale = rationale
    audit.record(session, actor, "hypothesis.verify", f"hypothesis:{h.id}", {"state": "supported"},
                 {"state": "verified", "rationale": rationale,
                  "evidence": [lk.evidence_id for lk in good]})
    session.flush()
    sm.transition(session, h.incident_id, "cause_verified", actor, role,
                  f"cause verified: {rationale}")
    return h
