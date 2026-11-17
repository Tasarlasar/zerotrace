"""Check tasks: assignment, completion, notifications (FR-044). People supply every result."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.models import CheckTask
from zerotrace.notifications.alerts import raise_alert

OUTCOMES = ("finding", "no_finding", "not_available")


def _task(session: Session, task_id: str) -> CheckTask:
    t = session.get(CheckTask, task_id)
    if t is None:
        raise ValidationFailed("unknown task")
    return t


def assign_task(session: Session, task_id: str, owner: str, due: datetime, actor: str, role: str,
                evidence_requested: str | None = None) -> CheckTask:
    rbac.assert_permitted(role, "task.assign")
    t = _task(session, task_id)
    if t.status not in ("open", "assigned"):
        raise ValidationFailed(f"a {t.status} task cannot be assigned")
    before = {"owner": t.owner, "due": str(t.due)}
    t.owner, t.due, t.status = owner, due, "assigned"
    if evidence_requested:
        t.evidence_required = evidence_requested
    audit.record(session, actor, "task.assign", f"check_task:{t.id}", before,
                 {"owner": owner, "due": str(due)})
    raise_alert(session, "task_assigned", "info", f"Check assigned to {owner}: {t.title}",
                incident_id=t.incident_id, target_role=t.owner_role,
                dedupe_key=f"task_assigned:{t.id}:{owner}:{due.isoformat()}")
    return t


def complete_task(session: Session, task_id: str, actor: str, role: str, result: str | None = None,
                  outcome: str | None = None, not_available_reason: str | None = None) -> CheckTask:
    """Completion needs a result, or "not available" with a reason (never an empty completion)."""
    rbac.assert_permitted(role, "task.complete")
    t = _task(session, task_id)
    if t.status in ("done", "superseded"):
        raise ValidationFailed(f"task is already {t.status}")
    if role == "PS" and t.owner != actor:
        raise PermissionDenied("a production supervisor can complete only tasks assigned to them")
    if not_available_reason and not_available_reason.strip():
        t.outcome, t.not_available_reason = "not_available", not_available_reason
    else:
        if not (result and result.strip()):
            raise ValidationFailed("record a result, or mark the check not available with a reason")
        outcome = outcome or "no_finding"
        if outcome not in ("finding", "no_finding"):
            raise ValidationFailed(f"outcome must be one of {list(OUTCOMES[:2])}")
        t.outcome = outcome
    t.result, t.status = result, "done"
    t.completed_by, t.completed_at = actor, datetime.now().replace(microsecond=0)
    audit.record(session, actor, "task.complete", f"check_task:{t.id}", None,
                 {"outcome": t.outcome, "result": result, "reason": not_available_reason})
    return t


def notify_due(session: Session, now: datetime | None = None, window_hours: int = 24) -> list[str]:
    """Alerts for tasks due within `window_hours` and for overdue tasks. Idempotent per task."""
    now = now or datetime.now()
    made = []
    for t in session.scalars(select(CheckTask).where(
            CheckTask.status.in_(("open", "assigned")), CheckTask.due.is_not(None))):
        if t.due < now:
            a = raise_alert(session, "task_overdue", "warning", f"Overdue: {t.title} (owner {t.owner})",
                            incident_id=t.incident_id, target_role="QM", dedupe_key=f"task_overdue:{t.id}")
        elif t.due - now <= timedelta(hours=window_hours):
            a = raise_alert(session, "task_due_soon", "info", f"Due within {window_hours} h: {t.title}",
                            incident_id=t.incident_id, target_role=t.owner_role,
                            dedupe_key=f"task_due:{t.id}")
        else:
            continue
        made.append(a.dedupe_key)
    return made
