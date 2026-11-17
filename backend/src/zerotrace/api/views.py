"""Read models: plain dicts built from stored records. Nothing here changes a decision."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zerotrace import rbac
from zerotrace.api.deps import customer_view
from zerotrace.correlation.incidents import incident_members
from zerotrace.investigation import hypotheses as hyp
from zerotrace.investigation import state as sm
from zerotrace.models import (
    Approval,
    ApprovalTask,
    Batch,
    CheckTask,
    CheckTemplate,
    Complaint,
    ComplaintBatchLink,
    ComplaintLabel,
    ComplaintLink,
    Draft,
    Evidence,
    EvidenceLink,
    Hypothesis,
    Incident,
    IncidentScope,
    Product,
    Resolution,
)
from zerotrace.resolution import remedies, safety, sla
from zerotrace.resolution.policy import load_policy
from zerotrace.trace import batch_candidates as bc

STATUS_ORDER = ("confirmed", "potential", "unverified")


def _scope_counts(session: Session, incident_id: str) -> dict:
    out: dict[str, dict[str, int]] = {"batch": dict.fromkeys(STATUS_ORDER, 0),
                                      "customer": dict.fromkeys(STATUS_ORDER, 0)}
    q = select(IncidentScope.entity_type, IncidentScope.impact_status, func.count()).where(
        IncidentScope.incident_id == incident_id, IncidentScope.entity_type.in_(("batch", "customer"))
    ).group_by(IncidentScope.entity_type, IncidentScope.impact_status)
    for etype, status, n in session.execute(q):
        out[etype][status] = n
    return out


def incident_summary(session: Session, inc: Incident, role: str) -> dict:
    """The fields every role may see. No customer or complaint text."""
    detail = inc.risk_detail or {}
    members = incident_members(session, inc.id)
    firsts = sorted(session.get(Complaint, m.complaint_id).received_at for m in members)
    pending = session.scalar(select(func.count()).select_from(ApprovalTask).where(
        ApprovalTask.incident_id == inc.id, ApprovalTask.status == "pending")) or 0
    return {
        "id": inc.id, "title": inc.title, "status": inc.status, "status_reason": inc.status_reason,
        "novel": bool(inc.novelty_flag), "risk": inc.risk_score, "band": inc.risk_band,
        "uncertainty": inc.uncertainty, "uncertainty_label": (detail.get("uncertainty") or {}).get("label"),
        "sort_key": detail.get("sort_key"), "risk_config_version": inc.risk_config_version,
        "n_complaints": len(members), "n_pending_batch": sum(m.membership == "pending_batch" for m in members),
        "first_complaint_at": firsts[0] if firsts else None, "last_complaint_at": firsts[-1] if firsts else None,
        "scope": _scope_counts(session, inc.id), "pending_approvals": pending,
        "created_at": inc.created_at, "plan_version": inc.plan_version,
    }


def incident_detail(session: Session, inc: Incident, role: str) -> dict:
    d = incident_summary(session, inc, role)
    detail = inc.risk_detail or {}
    d["risk_detail"] = detail.get("risk")
    d["uncertainty_detail"] = detail.get("uncertainty")
    d["units"] = detail.get("units")
    d["trend_note"] = detail.get("trend_note")
    d["allowed_transitions"] = [
        {"to": to, "permission": perm} for (frm, to), perm in sorted(sm.TRANSITIONS.items())
        if frm == inc.status and rbac.can(role, perm)]
    return d


def _labels(session: Session, cid: str) -> list[dict]:
    rows = session.scalars(select(ComplaintLabel).where(ComplaintLabel.complaint_id == cid,
                                                        ComplaintLabel.source != "historical")
                           .order_by(ComplaintLabel.is_primary.desc(), ComplaintLabel.confidence.desc()))
    return [{"label": r.label, "confidence": r.confidence, "source": r.source, "primary": r.is_primary}
            for r in rows]


def batch_candidates(session: Session, complaint_id: str) -> dict:
    links = bc.candidate_links(session, complaint_id)
    probs = bc.candidate_probabilities(links)
    out = []
    for lk in links:
        b = session.get(Batch, lk.batch_id)
        out.append({"batch_id": b.id, "batch_code": b.batch_code,
                    "product": session.get(Product, b.product_id).code, "status": lk.status, "method": lk.method,
                    "score": lk.score, "probability": round(probs.get(lk.batch_id, 0.0), 3),
                    "evidence": lk.evidence, "decided_by": lk.decided_by})
    firm = [session.get(Batch, x).batch_code for x in bc.firm_batch_ids(session, complaint_id)]
    return {"confirmed_batches": firm, "candidates": out,
            "needs_human_confirmation": not firm and bool(out),
            "note": "ZeroTrace ranks candidates. It never confirms a batch itself."}


def complaint_view(session: Session, c: Complaint, role: str, with_batch: bool = True) -> dict:
    prod = session.get(Product, c.product_id) if c.product_id else None
    d = {"id": c.id, "source_id": c.source_id, "received_at": c.received_at, "text": c.raw_text,
         "product": prod.code if prod else None, "product_name": prod.name if prod else None,
         "customer": customer_view(session, c.customer_id, role), "channel": c.channel,
         "reported_batch_text": c.reported_batch_text, "reported_serial_text": c.reported_serial_text,
         "safety_flag": c.safety_flag, "needs_review": c.needs_review, "review_reason": c.review_reason,
         "novel": c.novelty_flag, "novelty": c.novelty_detail, "dq_score": c.dq_score, "status": c.status,
         "labels": _labels(session, c.id), "extracted_ids": c.extracted_ids,
         "acknowledged_at": c.acknowledged_at}
    if with_batch:
        d["batch"] = batch_candidates(session, c.id)
    return d


def members_view(session: Session, incident_id: str, role: str) -> list[dict]:
    rows = incident_members(session, incident_id, include_watch=True)
    out = []
    for m in sorted(rows, key=lambda m: session.get(Complaint, m.complaint_id).received_at):
        c = session.get(Complaint, m.complaint_id)
        out.append({**complaint_view(session, c, role), "membership": m.membership, "link_score": m.link_score,
                    "link_explanation": m.explanation})
    return out


def pair_links(session: Session, incident_id: str) -> list[dict]:
    ids = [m.complaint_id for m in incident_members(session, incident_id, include_watch=True)]
    if not ids:
        return []
    rows = session.scalars(select(ComplaintLink).where(ComplaintLink.complaint_a_id.in_(ids),
                                                       ComplaintLink.complaint_b_id.in_(ids))
                           .order_by(ComplaintLink.score.desc()))
    return [{"a": session.get(Complaint, r.complaint_a_id).source_id, "b": session.get(Complaint, r.complaint_b_id).source_id,
             "score": r.score, "kind": r.kind, "config_version": r.config_version,
             "summary": (r.explanation or {}).get("summary"), "terms": (r.explanation or {}).get("terms")}
            for r in rows]


def scope_view(session: Session, incident_id: str, scope: dict, role: str) -> dict:
    """Group stored scope rows; confirmed, potential and unverified stay in separate lists."""
    rows = list(session.scalars(select(IncidentScope).where(IncidentScope.incident_id == incident_id)))
    groups: dict[str, list[dict]] = {k: [] for k in ("batch", "material_lot", "supplier", "production_run",
                                                      "customer", "serial_range")}
    deliveries = {k: {"lines": 0, "units": 0} for k in STATUS_ORDER}
    for r in rows:
        b = r.basis or {}
        if r.entity_type == "delivery":
            deliveries[r.impact_status]["lines"] += 1
            deliveries[r.impact_status]["units"] += b.get("qty") or 0
            continue
        if r.entity_type not in groups:
            continue
        item = {"entity_id": r.entity_id, "status": r.impact_status, **b}
        if r.entity_type == "batch":
            batch = session.get(Batch, r.entity_id)
            item["product"] = session.get(Product, batch.product_id).code
        if r.entity_type == "customer":
            item["customer"] = customer_view(session, r.entity_id, role)
            if item["customer"] is None:
                item.pop("customer_ref", None)
        groups[r.entity_type].append(item)
    for lst in groups.values():
        lst.sort(key=lambda i: (STATUS_ORDER.index(i["status"]),
                                str(i.get("batch_code") or i.get("customer_ref") or i.get("lot_code") or "")))
    return {"incident_id": incident_id, **groups, "deliveries": deliveries,
            "units_exposed": scope.get("units_exposed"), "lead_suspect_lots": scope.get("lead_suspect_lots"),
            "serial_ranges_detail": scope.get("serial_ranges"), "gaps": scope.get("gaps"),
            "status_meaning": {"confirmed": "a complainant confirmed on this batch", "potential": "shares an upstream "
                               "entity or a candidate batch, not confirmed", "unverified": "outside the suspect set or "
                               "unconfirmed, not cleared"}}


def plan_view(session: Session, incident_id: str) -> dict:
    inc = session.get(Incident, incident_id)
    rows = session.scalars(select(CheckTask).where(CheckTask.incident_id == incident_id,
                                                   CheckTask.status != "superseded")
                           .order_by(CheckTask.kind.desc(), CheckTask.rank))
    items = []
    for t in rows:
        tpl = session.get(CheckTemplate, t.template_id) if t.template_id else None
        items.append({"id": t.id, "kind": t.kind, "rank": t.rank, "code": tpl.code if tpl else None,
                      "title": t.title, "domain": t.domain, "why": t.reason, "priority": t.priority,
                      "terms": t.rank_terms, "owner": t.owner, "owner_role": t.owner_role, "due": t.due,
                      "status": t.status, "outcome": t.outcome, "result": t.result,
                      "not_available_reason": t.not_available_reason, "evidence_required": t.evidence_required,
                      "data_available": t.data_available, "completed_by": t.completed_by})
    return {"incident_id": incident_id, "plan_version": inc.plan_version, "checks": [i for i in items if i["kind"] == "check"],
            "data_requests": [i for i in items if i["kind"] != "check"]}


def evidence_view(ev: Evidence) -> dict:
    return {"id": ev.id, "source_ref": ev.source_ref, "source_kind": ev.source_kind, "description": ev.description,
            "weight": ev.weight, "observed_value": ev.observed_value, "ref_resolved": ev.ref_resolved,
            "added_by": ev.added_by, "reviewed_by": ev.reviewed_by, "created_at": ev.created_at}


def hypotheses_view(session: Session, incident_id: str) -> dict:
    """Hypotheses and verified findings are separate lists (gate H3)."""
    hypotheses, verified = [], []
    ranked = {r["hypothesis_id"]: r for r in hyp.rank_hypotheses(session, incident_id)}
    for hid, score in ranked.items():
        h = session.get(Hypothesis, hid)
        links = []
        for lk in session.scalars(select(EvidenceLink).where(EvidenceLink.hypothesis_id == hid)):
            links.append({"link_id": lk.id, "direction": lk.direction, "weight": lk.weight, "resolved": lk.resolved,
                          "note": lk.note, "evidence": evidence_view(session.get(Evidence, lk.evidence_id))})
        item = {"id": h.id, "statement": h.statement, "domain": h.domain, "state": h.state,
                "created_by": h.created_by, "proposed_cause": h.proposed_cause, "score": score,
                "links": links, "qualifying_evidence": len(sm.qualifying_evidence(session, hid))}
        if h.state == "verified":
            verified.append({**item, "verified_by": h.verified_by, "verified_at": h.verified_at,
                             "rationale": h.verification_rationale})
        else:
            hypotheses.append(item)
    evidence = [evidence_view(e) for e in session.scalars(select(Evidence).where(Evidence.incident_id == incident_id)
                                                          .order_by(Evidence.created_at))]
    return {"incident_id": incident_id, "hypotheses": hypotheses, "verified_findings": verified,
            "evidence": evidence,
            "note": "Hypotheses are unproven. Only a QM can verify one, and only with high-weight, "
                    "source-referenced evidence that is independent of the complaints."}


def approval_tasks_view(session: Session, incident_id: str | None = None, role: str | None = None,
                        status: str | None = "pending") -> list[dict]:
    q = select(ApprovalTask).order_by(ApprovalTask.urgent.desc(), ApprovalTask.created_at)
    if incident_id:
        q = q.where(ApprovalTask.incident_id == incident_id)
    if status:
        q = q.where(ApprovalTask.status == status)
    out = []
    for t in session.scalars(q):
        if role and role != "QM" and t.assigned_role != role:
            continue
        out.append({"id": t.id, "kind": t.kind, "status": t.status, "incident_id": t.incident_id,
                    "complaint_id": t.complaint_id, "assigned_role": t.assigned_role, "urgent": t.urgent,
                    "due_at": t.due_at, "summary": t.summary, "payload": t.payload, "decided_by": t.decided_by,
                    "decision_reason": t.decision_reason, "created_at": t.created_at})
    return out


def draft_view(d: Draft) -> dict:
    return {"id": d.id, "kind": d.kind, "subject": d.subject, "body": d.body, "status": d.status,
            "generator": d.generator, "approved_by": d.approved_by, "sent_by": d.sent_by, "sent_at": d.sent_at,
            "send_error": d.send_error}


def resolution_view(session: Session, r: Resolution, role: str, policy) -> dict:
    c = session.get(Complaint, r.complaint_id) if r.complaint_id else None
    approvals = [{"approver": a.approver, "role": a.role, "decision": a.decision, "reason": a.reason,
                  "at": a.decided_at} for a in session.scalars(select(Approval).where(Approval.resolution_id == r.id))]
    drafts = [draft_view(d) for d in session.scalars(select(Draft).where(Draft.resolution_id == r.id)
                                                      .order_by(Draft.created_at))]
    return {
        "id": r.id, "status": r.status, "tier": r.remedy_tier, "option": r.option, "rule_id": r.rule_id,
        "policy_version": r.policy_version, "origin": r.origin, "flags": r.flags, "qty": r.qty, "value": r.value,
        "explanation": (r.inputs or {}).get("rule_text"), "inputs": r.inputs,
        "blocked_reason": remedies.blocked_reason(session, r), "customer": customer_view(session, r.customer_id, role),
        "complaint": {"id": c.id, "source_id": c.source_id, "received_at": c.received_at} if c else None,
        "can_approve": r.status == "proposed" and rbac.can(role, f"remedy.approve.{r.remedy_tier}"),
        "approved_by": r.approved_by, "approvals": approvals, "drafts": drafts,
        "sla": _clock(session, c, policy), "needs_contact": r.needs_contact,
        "safety_blocked": safety.is_blocked(session, r.complaint_id),
    }


def _clock(session: Session, c: Complaint | None, policy) -> dict | None:
    return sla.sla_clock(session, c.id, policy) if c else None


def resolutions_view(session: Session, incident_id: str, role: str) -> dict:
    policy = load_policy(session)
    rows = list(session.scalars(select(Resolution).where(Resolution.incident_id == incident_id)
                                .order_by(Resolution.created_at)))
    return {"incident_id": incident_id, "policy_version": policy.version,
            "resolutions": [resolution_view(session, r, role, policy) for r in rows],
            "counts_by_status": dict(Counter(r.status for r in rows)),
            "safety_tasks": [t for t in approval_tasks_view(session, incident_id, None, None)
                             if t["kind"] == "safety_review"],
            "note": "Remedies are recommendations. Money, quarantine and safety actions need a person's approval."}


def link_count(session: Session, complaint_id: str) -> int:
    return session.scalar(select(func.count()).select_from(ComplaintBatchLink).where(
        ComplaintBatchLink.complaint_id == complaint_id)) or 0
