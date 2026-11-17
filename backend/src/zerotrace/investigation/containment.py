"""Containment recommendation (FR-036, AT-S1-09). A recommendation is a task awaiting QM approval.

ZeroTrace has no integration that writes to stock, ERP or MES systems, so even an approved
decision only records the decision; people carry out the hold (TRD 13.4, gate H2).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import ValidationFailed
from zerotrace.investigation import state as sm
from zerotrace.models import Approval, ApprovalTask, Batch, Incident, IncidentScope, Product

FIRM = ("confirmed", "potential")


def recommend_containment(session: Session, incident_id: str, actor: str = "system") -> ApprovalTask:
    rows = list(session.scalars(select(IncidentScope).where(IncidentScope.incident_id == incident_id)))
    batches, lots, left_out = [], [], []
    for r in rows:
        if r.entity_type == "batch":
            b = session.get(Batch, r.entity_id)
            item = {"product": session.get(Product, b.product_id).code, "batch_code": b.batch_code,
                    "status": r.impact_status, "basis": (r.basis or {}).get("basis")}
            (batches if r.impact_status in FIRM else left_out).append(item)
        elif r.entity_type == "material_lot" and r.impact_status in FIRM:
            lots.append({"lot_code": r.basis["lot_code"], "status": r.impact_status,
                         "basis": r.basis.get("basis")})
    key = lambda x: (x["product"], x["batch_code"])  # noqa: E731
    payload = {
        "action": "hold affected stock pending investigation (recommendation only)",
        "batches": sorted(batches, key=key), "lots": sorted(lots, key=lambda x: x["lot_code"]),
        "not_included_unverified_batches": sorted(left_out, key=key),
        "external_write": False,
        "note": "ZeroTrace does not change stock status anywhere. A person performs the hold.",
    }
    summary = ("Hold batches " + ", ".join(b["batch_code"] for b in payload["batches"])
               + (" and lot " + ", ".join(x["lot_code"] for x in payload["lots"]) if lots else ""))
    task = session.scalars(select(ApprovalTask).where(
        ApprovalTask.incident_id == incident_id, ApprovalTask.kind == "containment",
        ApprovalTask.status == "pending")).first()
    if task is None:
        task = ApprovalTask(incident_id=incident_id, kind="containment", status="pending",
                            assigned_role="QM", summary=summary, payload=payload,
                            source_system="zerotrace")
        session.add(task)
        audit.record(session, actor, "containment.recommend", f"incident:{incident_id}", None,
                     {"summary": summary})
    else:
        task.summary, task.payload = summary, payload
    session.flush()
    return task


def decide_containment(session: Session, task_id: str, approve: bool, actor: str, role: str,
                       reason: str) -> ApprovalTask:
    rbac.assert_permitted(role, "containment.approve")
    t = session.get(ApprovalTask, task_id)
    if t is None or t.kind != "containment":
        raise ValidationFailed("not a containment task")
    if t.status != "pending":
        raise ValidationFailed(f"containment already {t.status}")
    if not reason.strip():
        raise ValidationFailed("a reason is required")
    t.status = "approved" if approve else "rejected"
    t.decided_by, t.decision_reason = actor, reason
    from datetime import datetime
    t.decided_at = datetime.now().replace(microsecond=0)
    session.add(Approval(subject_type="containment", subject_id=t.id, approver=actor,
                         decision="approved" if approve else "rejected", reason=reason,
                         source_system="zerotrace"))
    audit.record(session, actor, "containment.decide", f"approval_task:{t.id}", {"status": "pending"},
                 {"status": t.status, "reason": reason})
    inc = session.get(Incident, t.incident_id)
    if approve and inc.status == "investigating":
        sm.transition(session, inc.id, "containment", actor, role, f"containment approved: {reason}")
    return t
