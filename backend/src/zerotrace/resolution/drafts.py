"""Customer message drafts (FR-054, TRD 9.5). Drafts are text for a person to review.

Facts come from stored, confirmed fields only. Nothing is sent unless a person approved the draft;
`send_approved` is the only function that writes to the mailbox and it refuses without an approver.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, config, rbac
from zerotrace.errors import ApprovalRequired, ValidationFailed
from zerotrace.models import (
    Approval,
    ApprovalTask,
    Complaint,
    Customer,
    Draft,
    Hypothesis,
    Incident,
    Product,
    Resolution,
)
from zerotrace.notifications import mailbox
from zerotrace.notifications.alerts import raise_alert
from zerotrace.resolution import safety
from zerotrace.resolution.llm_gateway import LLMGateway, render
from zerotrace.resolution.policy import Policy
from zerotrace.resolution.sla import add_business_days

KINDS = ("acknowledgement", "interim_update", "remedy_offer", "proactive_outreach", "closure",
         "delay_apology")
TEMPLATE_DIR = config.CONFIG_DIR / "templates"
SITUATION = {
    "confirmed": "Your report relates to a batch we are currently investigating. We have not found "
                 "the cause yet.",
    "potential": "We are checking whether the batch you received is part of a wider investigation.",
    "unverified": "We are checking whether the batch you received is part of a wider investigation.",
    "none": "We are looking into what you told us.",
}
REMEDY_TEXT = {
    "0": "",
    "1": "We would like to replace the affected units or refund them, whichever you prefer.",
    "2": "We would like to offer a replacement, a refund or a credit note, whichever you prefer.",
    "3": "A senior colleague will contact you about the right remedy.",
}
PROACTIVE_SITUATION = ("A batch that was delivered to you is part of an investigation into reports from "
                       "other customers. We do not know yet whether your units are affected.")


def _template(kind: str) -> str:
    return (TEMPLATE_DIR / f"{kind}.txt").read_text()


def build_facts(session: Session, kind: str, policy: Policy, *, complaint: Complaint | None,
                customer: Customer, incident: Incident | None, resolution: Resolution | None,
                impact: str = "none", product: Product | None = None, now: datetime | None = None) -> dict:
    """Placeholder values from verified fields. A cause appears only for a verified hypothesis."""
    now = now or datetime.now()
    nxt = add_business_days(now, policy.data["service_levels"]["interim_update_business_days"], policy.data)
    product = product or (session.get(Product, complaint.product_id) if complaint and complaint.product_id else None)
    cause_verified, cause_sentence = False, ""
    if incident is not None:
        h = session.scalars(select(Hypothesis).where(Hypothesis.incident_id == incident.id,
                                                     Hypothesis.state == "verified")).first()
        if h is not None:
            cause_verified = True
            cause_sentence = f"What we found: {h.verification_rationale}"
    tier = resolution.remedy_tier if resolution else "0"
    situation = PROACTIVE_SITUATION if kind == "proactive_outreach" else SITUATION.get(impact, SITUATION["none"])
    facts = {
        "customer_name": customer.name,
        "product_name": product.name if product else "your product",
        "complaint_ref": complaint.source_id if complaint else "",
        "received_date": complaint.received_at.strftime("%d %B %Y") if complaint else "",
        "next_update_date": nxt.strftime("%d %B %Y"),
        "situation": situation,
        "remedy_text": REMEDY_TEXT.get(tier, ""),
        "known": "We have received reports that may be linked. Several customers have contacted us.",
        "unknown": "We do not yet know the cause, and we do not yet know how many units are affected.",
        "next_steps": "Our quality team is running a series of checks. We will tell you what they find.",
        "cause_sentence": cause_sentence or "The investigation has ended.",
        "closing_remedy": ("Your remedy has been completed." if resolution and resolution.status in
                           ("fulfilled", "closed") else "If you are still waiting for a remedy, please reply."),
        "cause_verified": cause_verified,
    }
    return facts


def make_draft(session: Session, kind: str, policy: Policy, *, complaint: Complaint | None = None,
               customer: Customer, incident: Incident | None = None, resolution: Resolution | None = None,
               impact: str = "none", gateway: LLMGateway | None = None, actor: str = "system",
               now: datetime | None = None) -> Draft:
    if kind not in KINDS:
        raise ValidationFailed(f"unknown draft kind {kind}")
    cid = complaint.id if complaint else (resolution.complaint_id if resolution else None)
    if safety.is_blocked(session, cid):
        raise ApprovalRequired("drafts are blocked until a QM acknowledges the safety review")
    facts = build_facts(session, kind, policy, complaint=complaint, customer=customer, incident=incident,
                        resolution=resolution, impact=impact, now=now)
    text = _template(kind).format_map(facts)
    subject, _, body_text = text.partition("\n")
    template_body = body_text.lstrip("\n")
    body, generator, note = render(template_body, facts, gateway, session, actor)
    d = Draft(resolution_id=resolution.id if resolution else None, incident_id=incident.id if incident else None,
              complaint_id=complaint.id if complaint else None, customer_id=customer.id, kind=kind,
              subject=subject.removeprefix("Subject: ").strip(), body=body, template_body=template_body,
              status="draft", generator=generator, facts={k: v for k, v in facts.items() if k != "cause_verified"} | {
                  "note": note, "ai_generated": generator != "template"}, source_system="zerotrace")
    session.add(d)
    session.flush()
    audit.record(session, actor, "draft.create", f"draft:{d.id}", None,
                 {"kind": kind, "generator": generator, "customer": customer.source_ref})
    return d


def approve_draft(session: Session, draft_id: str, approver: str, role: str) -> Draft:
    rbac.assert_permitted(role, "message.approve")
    d = session.get(Draft, draft_id)
    if d is None or d.status != "draft":
        raise ValidationFailed("only a draft awaiting review can be approved")
    if safety.is_blocked(session, d.complaint_id):
        raise ApprovalRequired("blocked by an open safety review")
    d.status, d.approved_by, d.approved_at = "approved", approver, datetime.now().replace(microsecond=0)
    session.add(Approval(subject_type="draft", subject_id=d.id, approver=approver, role=role,
                        decision="approved", source_system="zerotrace"))
    audit.record(session, approver, "draft.approve", f"draft:{d.id}", {"status": "draft"},
                 {"status": "approved", "generator": d.generator})
    return d


def send_approved(session: Session, draft_id: str, actor: str, role: str,
                  directory: Path | None = None, sleep: Callable[[float], None] = time.sleep,
                  attempts: int = 3) -> Draft:
    """The only send path. Refuses unless a person approved the draft. A remedy offer also needs
    its remedy approved. Retries with backoff, then marks the draft `send_failed` and alerts."""
    rbac.assert_permitted(role, "message.send_approved")
    d = session.get(Draft, draft_id)
    if d is None:
        raise ValidationFailed("unknown draft")
    if d.status != "approved" or not d.approved_by:
        raise ApprovalRequired("a person must approve this draft before it is sent")
    if safety.is_blocked(session, d.complaint_id):
        raise ApprovalRequired("blocked by an open safety review")
    if d.kind == "remedy_offer":
        res = session.get(Resolution, d.resolution_id)
        if res is None or res.status not in ("approved", "offered", "accepted", "fulfilled", "closed"):
            raise ApprovalRequired("the remedy in this offer has not been approved")
    cust = session.get(Customer, d.customer_id)
    if not cust.contact:
        _need_contact(session, d, cust)
        raise ValidationFailed("customer has no contact details; a CSA task was created")
    last = None
    for n in range(1, attempts + 1):
        d.send_attempts = n
        try:
            mailbox.write_eml(d.id, cust.contact, d.subject or "", d.body, d.approved_by, directory)
            d.status, d.sent_by, d.sent_at, d.send_error = "sent", actor, datetime.now().replace(microsecond=0), None
            audit.record(session, actor, "draft.send", f"draft:{d.id}", {"status": "approved"},
                         {"status": "sent", "approved_by": d.approved_by})
            return d
        except OSError as exc:
            last = exc
            if n < attempts:
                sleep(2 ** n)
    d.status, d.send_error = "send_failed", str(last)
    raise_alert(session, "send_failed", "error", f"Sending draft {d.id} failed after {attempts} tries",
                complaint_id=d.complaint_id, target_role="CSA", dedupe_key=f"send_failed:{d.id}")
    audit.record(session, actor, "draft.send_failed", f"draft:{d.id}", None, {"error": str(last)})
    return d


def _need_contact(session: Session, d: Draft, cust: Customer) -> None:
    exists = session.scalars(select(ApprovalTask.id).where(
        ApprovalTask.kind == "obtain_contact", ApprovalTask.status == "pending",
        ApprovalTask.payload["customer_id"].as_string() == cust.id)).first()
    if exists:
        return
    session.add(ApprovalTask(kind="obtain_contact", status="pending", assigned_role="CSA",
                             complaint_id=d.complaint_id, summary=f"Obtain contact details for {cust.name}",
                             payload={"customer_id": cust.id}, source_system="zerotrace"))
    if d.resolution_id:
        session.get(Resolution, d.resolution_id).needs_contact = True
