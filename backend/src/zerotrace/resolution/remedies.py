"""Remedy proposals, approval tiers, abuse flags and the resolution state machine
(TRD 9, FR-051..058; gate H2).

ZeroTrace recommends. A remedy is created in state `proposed`, which is blocked: nothing can be
offered, sent or fulfilled until a person with the right authority has approved it. Interim remedies
(before the cause is known) follow the same path. Flags such as repeat claimant inform the approver
and never reject a claim.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.correlation.incidents import incident_members
from zerotrace.errors import ApprovalRequired, PermissionDenied, ValidationFailed
from zerotrace.models import (
    Approval,
    ApprovalTask,
    Batch,
    Complaint,
    Customer,
    Delivery,
    DeliveryLine,
    Draft,
    Hypothesis,
    Incident,
    IncidentScope,
    Product,
    Resolution,
)
from zerotrace.resolution import drafts, safety
from zerotrace.resolution.llm_gateway import LLMGateway
from zerotrace.resolution.policy import Decision, Policy, decide, event_rule
from zerotrace.resolution.sla import add_business_days
from zerotrace.trace import batch_candidates as bc

FIRM = ("confirmed", "potential")
CLOSED_INCIDENT = ("closed", "dismissed", "merged")
TERMINAL = ("closed", "waived", "rejected")
NEXT = {"approved": ("offered",), "offered": ("accepted", "declined"), "accepted": ("fulfilled",),
        "fulfilled": ("closed",), "declined": ("closed",)}
FACT_DEFAULTS: dict[str, Any] = {
    "safety_flag": False, "incident_open": False, "batch_impact": "none", "value": None, "qty": None,
    "claims_90d": 0, "value_mismatch": False, "incident_in_scope": False, "customer_complained": False,
    "cause_verified": False, "update_due": False,
}


def blocked_reason(session: Session, res: Resolution) -> str | None:
    """Why this remedy cannot be acted on yet, or None. `proposed` is always blocked."""
    if safety.is_blocked(session, res.complaint_id):
        return "safety review not acknowledged by a QM"
    if res.status == "proposed":
        return f"awaiting approval (tier {res.remedy_tier})"
    return None


def open_incident_of(session: Session, complaint_id: str) -> Incident | None:
    from zerotrace.models import IncidentComplaint
    for m in session.scalars(select(IncidentComplaint).where(
            IncidentComplaint.complaint_id == complaint_id,
            IncidentComplaint.membership.in_(("member", "pending_batch")))):
        inc = session.get(Incident, m.incident_id)
        if inc.status not in CLOSED_INCIDENT:
            return inc
    return None


def _impact(session: Session, c: Complaint, inc: Incident) -> str:
    firm = bc.firm_batch_ids(session, c.id)
    if firm:
        row = session.scalars(select(IncidentScope).where(
            IncidentScope.incident_id == inc.id, IncidentScope.entity_type == "batch",
            IncidentScope.entity_id == firm[0])).first()
        return row.impact_status if row else "potential"
    row = session.scalars(select(IncidentScope).where(
        IncidentScope.incident_id == inc.id, IncidentScope.entity_type == "customer",
        IncidentScope.entity_id == c.customer_id)).first()
    # no firm batch: the customer may have received an affected batch, but it is not confirmed
    return "potential" if row is not None and row.impact_status in FIRM else "unverified"


def _delivered_value(session: Session, c: Complaint) -> float | None:
    bids = bc.firm_batch_ids(session, c.id) or [lk.batch_id for lk in bc.candidate_links(session, c.id)]
    if not bids or not c.customer_id:
        return None
    total = session.scalars(select(DeliveryLine.value).join(Delivery, DeliveryLine.delivery_id == Delivery.id)
                            .where(Delivery.customer_id == c.customer_id, DeliveryLine.batch_id.in_(bids),
                                   Delivery.ship_date <= c.received_at)).all()
    vals = [v for v in total if v is not None]
    return sum(vals) if vals else None


def claim_facts(session: Session, c: Complaint, policy: Policy, qty: int | None = None,
                value: float | None = None) -> dict:
    inc = open_incident_of(session, c.id)
    qty = qty if qty is not None else policy.data["defaults"]["claim_qty"]
    prod = session.get(Product, c.product_id) if c.product_id else None
    if value is None and prod is not None and prod.unit_value is not None:
        value = round(qty * prod.unit_value, 2)
    window = timedelta(days=policy.data["claims"]["repeat_window_days"])
    claims = session.scalars(select(Complaint.id).where(
        Complaint.customer_id == c.customer_id, Complaint.received_at <= c.received_at,
        Complaint.received_at > c.received_at - window)).all()
    delivered = _delivered_value(session, c)
    f = dict(FACT_DEFAULTS)
    f.update({
        "safety_flag": bool(c.safety_flag), "incident_open": inc is not None,
        "batch_impact": _impact(session, c, inc) if inc else "none", "value": value, "qty": qty,
        "claims_90d": len(claims), "customer_complained": True,
        "incident_in_scope": inc is not None,
        "value_mismatch": bool(delivered is not None and value is not None and value > delivered),
        "delivered_value": delivered,
    })
    return f


def _json_safe(d: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in d.items()}


def _active(session: Session, **where) -> Resolution | None:
    q = select(Resolution).where(Resolution.status.notin_(TERMINAL))
    for k, v in where.items():
        q = q.where(getattr(Resolution, k) == v)
    return session.scalars(q).first()


def propose_for_complaint(session: Session, complaint_id: str, policy: Policy, actor: str = "system",
                          qty: int | None = None, value: float | None = None,
                          gateway: LLMGateway | None = None, now: datetime | None = None) -> Resolution | None:
    """Recommend a remedy and draft the messages. Nothing is approved, offered or sent."""
    existing = _active(session, complaint_id=complaint_id, origin="complaint")
    if existing:
        return existing
    c = session.get(Complaint, complaint_id)
    cust = session.get(Customer, c.customer_id) if c.customer_id else None
    if cust is None:
        session.add(ApprovalTask(kind="manual_review", status="pending", assigned_role="CSA",
                                 complaint_id=c.id, summary="Customer not resolved; no remedy can be proposed",
                                 source_system="zerotrace"))
        return None
    facts = claim_facts(session, c, policy, qty, value)
    d: Decision = decide(policy, facts)
    inc = open_incident_of(session, c.id)
    res = Resolution(
        complaint_id=c.id, incident_id=inc.id if inc else None, customer_id=cust.id, remedy_tier=d.tier,
        option=d.option, rule_id=d.rule_id, policy_version=policy.version, qty=facts["qty"],
        value=facts["value"], inputs=_json_safe({**facts, "rule_text": d.text, "policy_fallback": policy.fallback}),
        flags=d.flags, status="proposed", proposed_by=actor, origin="complaint", source_system="zerotrace")
    session.add(res)
    session.flush()
    audit.record(session, actor, "remedy.propose", f"resolution:{res.id}", None,
                 {"rule": d.rule_id, "policy_version": policy.version, "tier": d.tier, "flags": d.flags,
                  "inputs": res.inputs})
    if d.tier == "S":
        safety.escalate_safety(session, c.id, actor)
        return res
    if not d.matched:
        session.add(ApprovalTask(kind="manual_review", status="pending", assigned_role="CSA",
                                 complaint_id=c.id, resolution_id=res.id,
                                 summary="No policy rule matched; review the remedy by hand",
                                 payload={"inputs": res.inputs}, source_system="zerotrace"))
    impact = facts["batch_impact"]
    drafts.make_draft(session, "acknowledgement", policy, complaint=c, customer=cust, incident=inc,
                      resolution=res, impact=impact, gateway=gateway, actor=actor, now=now)
    if d.tier in ("1", "2", "3"):
        drafts.make_draft(session, "remedy_offer", policy, complaint=c, customer=cust, incident=inc,
                          resolution=res, impact=impact, gateway=gateway, actor=actor, now=now)
    return res


def _scope_customer_products(session: Session, incident_id: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in session.scalars(select(IncidentScope).where(
            IncidentScope.incident_id == incident_id, IncidentScope.entity_type == "delivery")):
        if r.impact_status not in FIRM:
            continue
        cust = session.scalars(select(Customer).where(Customer.source_ref == r.basis["customer_ref"])).one()
        b = session.scalars(select(Batch).where(Batch.batch_code == r.basis["batch_code"])).first()
        e = out.setdefault(cust.id, {"deliveries": [], "status": r.impact_status, "product_id": None})
        e["deliveries"].append(r.basis["delivery_ref"])
        if r.impact_status == "confirmed":
            e["status"] = "confirmed"
        e["product_id"] = e["product_id"] or (b.product_id if b else None)
    return out


def propose_proactive(session: Session, incident: Incident, customer_id: str, info: dict, policy: Policy,
                      actor: str = "system", gateway: LLMGateway | None = None,
                      now: datetime | None = None) -> Resolution | None:
    """Rule R-040: reach out to a customer in scope who has not complained."""
    if _active(session, incident_id=incident.id, customer_id=customer_id, origin="proactive"):
        return None
    facts = {**FACT_DEFAULTS, "incident_in_scope": True, "customer_complained": False}
    out = event_rule(policy, "R-040", facts)
    if out is None:
        return None
    prod = session.get(Product, info["product_id"]) if info["product_id"] else None
    cap = policy.data["tiers"]["1"]["cap_value"]
    tier = "1" if prod is not None and prod.unit_value is not None and prod.unit_value <= cap else "0"
    cust = session.get(Customer, customer_id)
    res = Resolution(
        incident_id=incident.id, customer_id=customer_id, remedy_tier=tier, origin="proactive",
        option="proactive_outreach", rule_id="R-040", policy_version=policy.version, qty=1,
        value=prod.unit_value if prod else None, status="proposed", proposed_by=actor, flags=[],
        inputs={"deliveries": info["deliveries"], "impact_status": info["status"],
                "rule_text": policy.rules["R-040"]["text"]}, source_system="zerotrace")
    session.add(res)
    session.flush()
    audit.record(session, actor, "remedy.propose", f"resolution:{res.id}", None,
                 {"rule": "R-040", "policy_version": policy.version, "tier": tier, "proactive": True})
    drafts.make_draft(session, "proactive_outreach", policy, customer=cust, incident=incident, resolution=res,
                      impact=info["status"], gateway=gateway, actor=actor, now=now)
    return res


def draft_interim_update(session: Session, resolution: Resolution, policy: Policy, actor: str = "system",
                         requested: bool = False, gateway: LLMGateway | None = None,
                         now: datetime | None = None) -> Draft | None:
    """Rule R-050: an interim update is due at least every 3 business days, or on request."""
    now = now or datetime.now()
    inc = session.get(Incident, resolution.incident_id) if resolution.incident_id else None
    if inc is None or inc.status in CLOSED_INCIDENT:
        return None
    last = session.scalars(select(Draft).where(
        Draft.resolution_id == resolution.id, Draft.kind == "interim_update",
        Draft.status != "send_failed").order_by(Draft.created_at.desc())).first()
    gap = policy.data["service_levels"]["interim_update_business_days"]
    due = last is None or now >= add_business_days(last.created_at, gap, policy.data)
    facts = {**FACT_DEFAULTS, "cause_verified": False, "update_due": due or requested}
    if event_rule(policy, "R-050", facts) is None:
        return None
    c = session.get(Complaint, resolution.complaint_id) if resolution.complaint_id else None
    cust = session.get(Customer, resolution.customer_id)
    impact = (resolution.inputs or {}).get("batch_impact") or (resolution.inputs or {}).get("impact_status") or "none"
    return drafts.make_draft(session, "interim_update", policy, complaint=c, customer=cust, incident=inc,
                             resolution=resolution, impact=impact, gateway=gateway, actor=actor, now=now)


def propose_for_incident(session: Session, incident_id: str, policy: Policy, actor: str = "system",
                         gateway: LLMGateway | None = None, now: datetime | None = None,
                         proactive: bool = True) -> dict:
    """Bulk proposals (FR-056): one per complaining customer, plus proactive outreach for customers
    in confirmed or potential scope who have not complained. Each is reviewed on its own.
    The pipeline passes `proactive=False`: outreach to customers who have not complained is
    proposed on request, because scope can still change while an incident forms."""
    inc = session.get(Incident, incident_id)
    members = incident_members(session, incident_id)
    complaining = set()
    made, interim = [], []
    for m in members:
        c = session.get(Complaint, m.complaint_id)
        if c.customer_id:
            complaining.add(c.customer_id)
        res = propose_for_complaint(session, c.id, policy, actor, gateway=gateway, now=now)
        if res is not None:
            made.append(res)
            if res.remedy_tier != "S":
                d = draft_interim_update(session, res, policy, actor, gateway=gateway, now=now)
                if d is not None:
                    interim.append(d)
    proactive_made = []
    for cust_id, info in (_scope_customer_products(session, incident_id).items() if proactive else ()):
        if cust_id in complaining:
            continue
        res = propose_proactive(session, inc, cust_id, info, policy, actor, gateway, now)
        if res is not None:
            proactive_made.append(res)
    return {"complaint_resolutions": made, "proactive": proactive_made, "interim_drafts": interim}


def draft_closure_updates(session: Session, incident_id: str, policy: Policy, actor: str = "system",
                          gateway: LLMGateway | None = None, now: datetime | None = None) -> list[Draft]:
    """Rule R-060: when the cause is verified, draft a closure update for every customer in scope."""
    inc = session.get(Incident, incident_id)
    verified = session.scalars(select(Hypothesis.id).where(
        Hypothesis.incident_id == incident_id, Hypothesis.state == "verified")).first()
    if event_rule(policy, "R-060", {**FACT_DEFAULTS, "cause_verified": verified is not None}) is None:
        return []
    out = []
    for res in session.scalars(select(Resolution).where(Resolution.incident_id == incident_id)):
        if safety.is_blocked(session, res.complaint_id) or res.status in ("rejected",):
            continue
        if session.scalars(select(Draft.id).where(Draft.resolution_id == res.id, Draft.kind == "closure")).first():
            continue
        c = session.get(Complaint, res.complaint_id) if res.complaint_id else None
        out.append(drafts.make_draft(session, "closure", policy, complaint=c, customer=session.get(Customer, res.customer_id),
                                     incident=inc, resolution=res, impact="confirmed", gateway=gateway,
                                     actor=actor, now=now))
    return out


# ----------------------------------------------------------------- approval and states
def _approvals(session: Session, res: Resolution) -> list[Approval]:
    return list(session.scalars(select(Approval).where(
        Approval.resolution_id == res.id, Approval.decision == "approved")))


def approve_resolution(session: Session, resolution_id: str, approver: str, role: str, reason: str) -> Resolution:
    """Record a human approval. The role's permission for the tier is checked before anything is
    written, so a refused attempt leaves no state change (TRD 9.6). Tier 3 needs both the QM and a
    commercial authority; no seeded role holds the latter, so tier 3 stays pending (open question)."""
    res = session.get(Resolution, resolution_id)
    if res is None:
        raise ValidationFailed("unknown resolution")
    if res.status != "proposed":
        raise ValidationFailed(f"a {res.status} remedy cannot be approved")
    tier = res.remedy_tier
    allowed = [f"remedy.approve.{tier}"] + (["remedy.approve.commercial"] if tier == "3" else [])
    if not any(rbac.can(role, p) for p in allowed):
        raise PermissionDenied(f"role {role} cannot approve a tier {tier} remedy",
                               {"required": allowed})
    rbac.assert_not_self_approval(res.proposed_by, approver)
    if safety.is_blocked(session, res.complaint_id):
        raise ApprovalRequired("a QM must acknowledge the safety review first")
    if not reason.strip():
        raise ValidationFailed("a reason is required")
    session.add(Approval(resolution_id=res.id, subject_type="resolution", subject_id=res.id,
                        approver=approver, role=role, decision="approved", reason=reason,
                        source_system="zerotrace"))
    session.flush()
    got = _approvals(session, res)
    need_commercial = tier == "3"
    complete = any(rbac.can(a.role, "remedy.approve.3") for a in got) and (
        not need_commercial or any(rbac.can(a.role, "remedy.approve.commercial") for a in got))
    audit.record(session, approver, "remedy.approve", f"resolution:{res.id}", {"status": res.status},
                 {"role": role, "tier": tier, "complete": complete, "reason": reason})
    if complete or tier != "3":
        res.status, res.approved_by = "approved", approver
        res.approved_at = datetime.now().replace(microsecond=0)
    return res


def reject_resolution(session: Session, resolution_id: str, approver: str, role: str, reason: str) -> Resolution:
    res = session.get(Resolution, resolution_id)
    if res is None or res.status != "proposed":
        raise ValidationFailed("only a proposed remedy can be rejected")
    if not rbac.can(role, f"remedy.approve.{res.remedy_tier}"):
        raise PermissionDenied(f"role {role} cannot decide a tier {res.remedy_tier} remedy")
    if not reason.strip():
        raise ValidationFailed("a reason is required")
    session.add(Approval(resolution_id=res.id, subject_type="resolution", subject_id=res.id,
                        approver=approver, role=role, decision="rejected", reason=reason,
                        source_system="zerotrace"))
    res.status = "rejected"
    audit.record(session, approver, "remedy.reject", f"resolution:{res.id}", {"status": "proposed"},
                 {"status": "rejected", "reason": reason})
    return res


def advance(session: Session, resolution_id: str, to: str, actor: str, role: str, note: str = "") -> Resolution:
    """Offered, Accepted, Declined, Fulfilled, Closed. Offering needs the remedy approved and a sent
    message (or a note saying how it was offered)."""
    rbac.assert_permitted(role, "remedy.manage")
    res = session.get(Resolution, resolution_id)
    if res is None:
        raise ValidationFailed("unknown resolution")
    if res.status == "proposed":
        raise ApprovalRequired(blocked_reason(session, res) or "awaiting approval")
    if to not in NEXT.get(res.status, ()):
        raise ValidationFailed(f"cannot move a {res.status} remedy to {to}", {"allowed": NEXT.get(res.status, ())})
    if to == "offered":
        if safety.is_blocked(session, res.complaint_id):
            raise ApprovalRequired("blocked by an open safety review")
        sent = session.scalars(select(Draft.id).where(
            Draft.resolution_id == res.id, Draft.kind.in_(("remedy_offer", "proactive_outreach")),
            Draft.status == "sent")).first()
        if not sent and not note.strip():
            raise ValidationFailed("send the approved offer, or record how the offer was made")
    if to in ("accepted", "declined"):
        res.customer_response = note or to
    before = res.status
    res.status = to
    audit.record(session, actor, "remedy.advance", f"resolution:{res.id}", {"status": before},
                 {"status": to, "note": note})
    return res


def waive(session: Session, resolution_id: str, actor: str, role: str, reason: str) -> Resolution:
    rbac.assert_permitted(role, "remedy.waive")
    res = session.get(Resolution, resolution_id)
    if res is None or res.status in TERMINAL:
        raise ValidationFailed("nothing to waive")
    if not reason.strip():
        raise ValidationFailed("a reason is required to waive")
    before = res.status
    res.status, res.waived_by, res.waive_reason = "waived", actor, reason
    audit.record(session, actor, "remedy.waive", f"resolution:{res.id}", {"status": before},
                 {"status": "waived", "reason": reason})
    return res
