"""Incident lifecycle state machine with role guards (TRD 6.3).

Only people move an incident. The system can create `candidate` incidents and flag possible
recurrence; it has no transition of its own. Every transition needs a reason and is audited.
There is no state meaning "declared safe" (TRD 13.4).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import InvalidTransition, ValidationFailed
from zerotrace.models import (
    ApprovalTask,
    Capa,
    Evidence,
    EvidenceLink,
    Hypothesis,
    Incident,
    Resolution,
)

STATES = ("candidate", "triage", "investigating", "containment", "cause_proposed",
          "cause_verified", "actions_in_progress", "monitoring", "closed", "dismissed")

# (from, to) -> permission required to make the move
TRANSITIONS: dict[tuple[str, str], str] = {
    ("candidate", "triage"): "incident.write",
    ("candidate", "dismissed"): "incident.write",
    ("triage", "investigating"): "incident.confirm",
    ("triage", "dismissed"): "incident.write",
    ("investigating", "containment"): "containment.approve",
    ("containment", "investigating"): "incident.write",
    ("containment", "cause_proposed"): "incident.write",
    ("investigating", "cause_proposed"): "incident.write",
    ("cause_proposed", "cause_verified"): "cause.verify",
    ("cause_proposed", "investigating"): "cause.verify",
    ("cause_verified", "actions_in_progress"): "capa.approve",
    ("actions_in_progress", "monitoring"): "capa.approve",
    ("monitoring", "investigating"): "incident.write",
    ("monitoring", "closed"): "incident.close",
}
TERMINAL_RESOLUTION = ("closed", "waived", "rejected")


def qualifying_evidence(session: Session, hypothesis_id: str) -> list[EvidenceLink]:
    """Supporting links that count towards verification: high weight, a source reference, and
    independent of the complaints that raised the hypothesis (TRD 8.4)."""
    out = []
    for lk in session.scalars(select(EvidenceLink).where(
            EvidenceLink.hypothesis_id == hypothesis_id, EvidenceLink.direction == "supports",
            EvidenceLink.weight == "high")):
        ev = session.get(Evidence, lk.evidence_id)
        if ev.source_ref and ev.source_ref.strip() and ev.source_kind != "complaint":
            out.append(lk)
    return out


def unresolved_high_contradictions(session: Session, hypothesis_id: str) -> list[EvidenceLink]:
    return list(session.scalars(select(EvidenceLink).where(
        EvidenceLink.hypothesis_id == hypothesis_id, EvidenceLink.direction == "contradicts",
        EvidenceLink.weight == "high", EvidenceLink.resolved.is_(False))))


def verified_hypotheses(session: Session, incident_id: str) -> list[Hypothesis]:
    return [h for h in session.scalars(select(Hypothesis).where(
        Hypothesis.incident_id == incident_id, Hypothesis.state == "verified"))
        if h.verified_by and qualifying_evidence(session, h.id)]


def _guard(session: Session, inc: Incident, to: str) -> None:
    def need(ok: bool, msg: str) -> None:
        if not ok:
            raise InvalidTransition(msg, {"from": inc.status, "to": to})
    if (inc.status, to) == ("investigating", "containment"):
        need(session.scalars(select(ApprovalTask.id).where(
            ApprovalTask.incident_id == inc.id, ApprovalTask.kind == "containment",
            ApprovalTask.status == "approved")).first() is not None,
            "containment needs a QM-approved containment decision")
    if to == "cause_proposed":
        need(session.scalars(select(Hypothesis.id).where(
            Hypothesis.incident_id == inc.id, Hypothesis.proposed_cause.is_(True),
            Hypothesis.state.notin_(("refuted",)))).first() is not None,
            "a cause must be proposed on a hypothesis first")
    if to == "cause_verified":
        need(bool(verified_hypotheses(session, inc.id)),
             "closing as root-cause verified needs a verified hypothesis with at least one "
             "high-weight, source-referenced, independent supporting evidence item")
    if to == "actions_in_progress":
        need(session.scalars(select(Capa.id).where(
            Capa.incident_id == inc.id, Capa.status.in_(("approved", "verified")))).first()
            is not None, "a CAPA must be approved first")
    if to == "monitoring":
        capas = list(session.scalars(select(Capa).where(
            Capa.incident_id == inc.id, Capa.status.in_(("approved", "verified")))))
        need(bool(capas) and all(c.status == "verified" for c in capas),
             "every approved CAPA must have its actions verified")
    if to == "closed":
        need(bool(verified_hypotheses(session, inc.id)), "no verified root cause")
        capas = list(session.scalars(select(Capa).where(Capa.incident_id == inc.id,
                                                        Capa.status.in_(("approved", "verified")))))
        need(bool(capas) and all(c.effectiveness == "effective" and c.effectiveness_signed_by
                                 for c in capas),
             "CAPA effectiveness must be confirmed by a person")
        open_res = [r.id for r in session.scalars(select(Resolution).where(
            Resolution.incident_id == inc.id)) if r.status not in TERMINAL_RESOLUTION]
        need(not open_res, "every customer resolution must be Closed or waived with a reason")


def transition(session: Session, incident_id: str, to: str, actor: str, role: str,
               reason: str) -> Incident:
    inc = session.get(Incident, incident_id)
    if inc is None:
        raise ValidationFailed("unknown incident")
    perm = TRANSITIONS.get((inc.status, to))
    if perm is None:
        raise InvalidTransition(f"cannot move from {inc.status} to {to}",
                                {"from": inc.status, "to": to,
                                 "allowed": sorted(t for (f, t) in TRANSITIONS if f == inc.status)})
    rbac.assert_permitted(role, perm)
    if not reason or not reason.strip():
        raise ValidationFailed("a reason is required for every transition")
    _guard(session, inc, to)
    before = inc.status
    inc.status, inc.status_reason = to, reason
    if (before, to) == ("cause_proposed", "investigating"):      # QM rejected the proposed cause
        for h in session.scalars(select(Hypothesis).where(Hypothesis.incident_id == incident_id)):
            h.proposed_cause = False
    audit.record(session, actor, "incident.transition", f"incident:{incident_id}",
                 {"status": before}, {"status": to, "reason": reason, "role": role})
    session.flush()
    if to == "closed":
        from zerotrace.investigation import learning
        learning.on_closure(session, incident_id, actor)
    return inc
