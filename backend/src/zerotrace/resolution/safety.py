"""Safety-critical escalation (FR-053, rule R-001, TRD 9.2 tier S).

A safety-flagged complaint opens an urgent QM task and a critical alert at once. Until a QM
acknowledges the task, no remedy can be approved and no draft can be created or sent. The system
never offers a remedy, wording or a statement that a product is safe.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import ValidationFailed
from zerotrace.models import ApprovalTask, Complaint
from zerotrace.notifications.alerts import raise_alert


def escalate_safety(session: Session, complaint_id: str, actor: str = "system",
                    ack_hours: float = 1.0) -> ApprovalTask:
    existing = session.scalars(select(ApprovalTask).where(
        ApprovalTask.complaint_id == complaint_id, ApprovalTask.kind == "safety_review")).first()
    if existing:
        return existing
    c = session.get(Complaint, complaint_id)
    t = ApprovalTask(
        complaint_id=complaint_id, kind="safety_review", status="pending", assigned_role="QM",
        urgent=True, due_at=c.received_at + timedelta(hours=ack_hours),
        summary=f"Possible safety issue in complaint {c.source_id}. Do not offer a remedy until reviewed.",
        payload={"banner": "do not offer remedy until reviewed", "complaint_ref": c.source_id,
                 "review_reason": c.review_reason}, source_system="zerotrace")
    session.add(t)
    raise_alert(session, "safety_escalation", "critical", t.summary, complaint_id=complaint_id,
                target_role="QM", dedupe_key=f"safety:{complaint_id}")
    audit.record(session, actor, "safety.escalate", f"complaint:{complaint_id}", None,
                 {"task": "safety_review", "due_at": str(t.due_at)})
    session.flush()
    return t


def is_blocked(session: Session, complaint_id: str | None) -> bool:
    """True while a safety review for this complaint is unacknowledged."""
    if not complaint_id:
        return False
    return session.scalars(select(ApprovalTask.id).where(
        ApprovalTask.complaint_id == complaint_id, ApprovalTask.kind == "safety_review",
        ApprovalTask.status == "pending")).first() is not None


def acknowledge_safety(session: Session, task_id: str, actor: str, role: str, note: str) -> ApprovalTask:
    rbac.assert_permitted(role, "safety.acknowledge")
    t = session.get(ApprovalTask, task_id)
    if t is None or t.kind != "safety_review":
        raise ValidationFailed("not a safety review task")
    if t.status != "pending":
        raise ValidationFailed(f"already {t.status}")
    if not note.strip():
        raise ValidationFailed("record what was reviewed")
    t.status, t.decided_by, t.decision_reason = "acknowledged", actor, note
    t.decided_at = datetime.now().replace(microsecond=0)
    audit.record(session, actor, "safety.acknowledge", f"approval_task:{t.id}", {"status": "pending"},
                 {"status": "acknowledged", "note": note})
    return t
