"""Acknowledgement clock in business hours (FR-050, TRD 9.4)."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import ValidationFailed
from zerotrace.models import Complaint, Resolution
from zerotrace.notifications.alerts import raise_alert
from zerotrace.resolution.policy import Policy


def _hours(cfg: dict) -> tuple[int, int, set[int]]:
    h = cfg["business_hours"]
    sh, sm_ = map(int, h["start"].split(":"))
    eh, em = map(int, h["end"].split(":"))
    return sh * 60 + sm_, eh * 60 + em, set(h["days"])


def add_business_hours(start: datetime, hours: float, cfg: dict) -> datetime:
    """Move `hours` forward counting only business time. Weekends and out-of-hours are skipped."""
    open_m, close_m, days = _hours(cfg)
    remaining = round(hours * 60)
    t = start
    while True:
        if t.weekday() in days and open_m <= t.hour * 60 + t.minute < close_m:
            room = close_m - (t.hour * 60 + t.minute)
            step = min(room, remaining)
            t += timedelta(minutes=step)
            remaining -= step
            if remaining <= 0:
                return t
        else:
            if t.weekday() in days and t.hour * 60 + t.minute < open_m:
                t = t.replace(hour=open_m // 60, minute=open_m % 60, second=0, microsecond=0)
            else:
                t = (t + timedelta(days=1)).replace(hour=open_m // 60, minute=open_m % 60, second=0,
                                                    microsecond=0)


def business_minutes_between(a: datetime, b: datetime, cfg: dict) -> float:
    if b <= a:
        return 0.0
    open_m, close_m, days = _hours(cfg)
    total, day = 0.0, a.replace(hour=0, minute=0, second=0, microsecond=0)
    while day <= b:
        if day.weekday() in days:
            lo = max(a, day + timedelta(minutes=open_m))
            hi = min(b, day + timedelta(minutes=close_m))
            if hi > lo:
                total += (hi - lo).total_seconds() / 60
        day += timedelta(days=1)
    return total


def add_business_days(start: datetime, n: int, cfg: dict) -> datetime:
    _, _, days = _hours(cfg)
    t, left = start, n
    while left > 0:
        t += timedelta(days=1)
        if t.weekday() in days:
            left -= 1
    return t


def sla_clock(session: Session, complaint_id: str, policy: Policy, now: datetime | None = None) -> dict:
    """The clock a CSA sees: due time, share elapsed and state (ok, warning at 75%, breached)."""
    now = now or datetime.now()
    c = session.get(Complaint, complaint_id)
    sl = policy.data["service_levels"]
    target = sl["acknowledge_safety_hours"] if c.safety_flag else sl["acknowledge_business_hours"]
    due = add_business_hours(c.received_at, target, policy.data)
    end = c.acknowledged_at or now
    elapsed = business_minutes_between(c.received_at, end, policy.data) / (target * 60)
    if c.acknowledged_at:
        state = "acknowledged" if c.acknowledged_at <= due else "acknowledged_late"
    elif elapsed >= 1:
        state = "breached"
    elif elapsed >= sl.get("alert_at_fraction", 0.75):
        state = "warning"
    else:
        state = "ok"
    return {"complaint_id": complaint_id, "target_business_hours": target, "started_at": c.received_at,
            "due_at": due, "elapsed_fraction": round(elapsed, 3), "state": state,
            "acknowledged_at": c.acknowledged_at}


def acknowledge(session: Session, complaint_id: str, actor: str, role: str,
                at: datetime | None = None) -> Complaint:
    rbac.assert_permitted(role, "remedy.manage")
    c = session.get(Complaint, complaint_id)
    if c is None:
        raise ValidationFailed("unknown complaint")
    if c.acknowledged_at is None:
        c.acknowledged_at, c.acknowledged_by = at or datetime.now().replace(microsecond=0), actor
        audit.record(session, actor, "complaint.acknowledge", f"complaint:{complaint_id}", None,
                     {"at": str(c.acknowledged_at)})
    return c


def check_slas(session: Session, policy: Policy, now: datetime | None = None) -> list[str]:
    """Alerts for complaints ZeroTrace is handling (those with a remedy proposal) that are not
    acknowledged: warning at 75% elapsed, breach to the QM. One alert per complaint and level."""
    now = now or datetime.now()
    made = []
    ids = set(session.scalars(select(Resolution.complaint_id).where(
        Resolution.complaint_id.is_not(None), Resolution.origin == "complaint")))
    for cid in sorted(ids):
        c = session.get(Complaint, cid)
        if c.acknowledged_at:
            continue
        clock = sla_clock(session, cid, policy, now)
        if clock["state"] == "warning":
            raise_alert(session, "sla_warning", "warning",
                        f"Acknowledgement for {c.source_id} is {clock['elapsed_fraction']:.0%} used",
                        complaint_id=cid, target_role="CSA", dedupe_key=f"sla_warn:{cid}")
            made.append(f"sla_warn:{cid}")
        elif clock["state"] == "breached":
            raise_alert(session, "sla_breach", "error", f"Acknowledgement for {c.source_id} is overdue",
                        complaint_id=cid, target_role="QM", dedupe_key=f"sla_breach:{cid}")
            made.append(f"sla_breach:{cid}")
    return made
