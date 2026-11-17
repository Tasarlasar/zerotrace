"""KPIs K1, K3, K6, K7, K8, K9, K10, K11, K12, K14, K17, K19 (TRD 12). Each result carries its formula,
period, numerator, denominator and caveat (FR-094). A KPI with no data is reported as such, never as 0.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zerotrace.analytics.pareto import data_end, primary_categories
from zerotrace.correlation.incidents import incident_members
from zerotrace.models import (
    AuditEvent,
    CheckTask,
    Complaint,
    ComplaintBatchLink,
    Incident,
    Resolution,
    ShipmentVolume,
)

WALL_CLOCK_NOTE = ("uses the time actions were recorded in ZeroTrace; complaints replayed from synthetic "
                   "history carry their original dates, so these durations are inflated in the demo")


def _kpi(kid: str, name: str, direction: str, formula: str, period: str, *, value=None, unit: str = "",
         numerator=None, denominator=None, caveat: str | None = None, extra: dict | None = None) -> dict:
    return {"id": kid, "name": name, "direction": direction, "formula": formula, "period": period,
            "value": value, "unit": unit, "numerator": numerator, "denominator": denominator,
            "caveat": caveat, "available": value is not None, **(extra or {})}


def _hours(delta: timedelta) -> float:
    return round(delta.total_seconds() / 3600, 2)


def _transition_times(session: Session) -> dict[str, dict[str, datetime]]:
    """incident id -> status -> first time recorded."""
    out: dict[str, dict[str, datetime]] = defaultdict(dict)
    for ev in session.scalars(select(AuditEvent).where(AuditEvent.action == "incident.transition")
                              .order_by(AuditEvent.id)):
        status = (ev.after or {}).get("status")
        iid = ev.entity.split(":", 1)[1]
        out[iid].setdefault(status, ev.at)
    return out


def compute_kpis(session: Session, months: int = 12, end: datetime | None = None) -> dict:
    end = end or data_end(session) or datetime.now()
    start = end - timedelta(days=30 * months)
    period = f"{start:%Y-%m-%d} to {end:%Y-%m-%d}"
    in_period = [Complaint.received_at >= start, Complaint.received_at <= end]
    n_complaints = session.scalar(select(func.count()).select_from(Complaint).where(*in_period)) or 0
    kpis: list[dict] = []

    # K1 complaint rate per million units
    periods = {f"{start + timedelta(days=30 * i):%Y-%m}" for i in range(months + 1)}
    periods = {p for p in periods if f"{start:%Y-%m}" <= p <= f"{end:%Y-%m}"}
    units = session.scalar(select(func.sum(ShipmentVolume.units)).where(ShipmentVolume.period.in_(periods)))
    kpis.append(_kpi(
        "K1", "Complaint rate per million units", "down", "complaints in period / units shipped in period x 1,000,000",
        period, value=round(n_complaints / units * 1e6, 2) if units else None, unit="per million units",
        numerator=n_complaints, denominator=units or None,
        caveat=None if units else "not normalisable: no units shipped recorded for this period"))

    # K3 repeat-complaint rate (same product and category within 12 months)
    cats = primary_categories(session)
    rows = list(session.execute(select(Complaint.id, Complaint.received_at, Complaint.product_id)
                                .where(Complaint.received_at <= end).order_by(Complaint.received_at)))
    last_seen: dict[tuple, datetime] = {}
    repeats = counted = 0
    for cid, at, pid in rows:
        key = (pid, cats.get(cid))
        prior = last_seen.get(key)
        if at >= start:
            counted += 1
            if pid and cid in cats and prior is not None and at - prior <= timedelta(days=365):
                repeats += 1
        last_seen[key] = at
    kpis.append(_kpi(
        "K3", "Repeat-complaint rate", "down",
        "complaints with an earlier complaint on the same product and category within 12 months / all complaints",
        period, value=round(repeats / counted, 4) if counted else None, unit="share", numerator=repeats,
        denominator=counted, caveat="line is not part of the match in this version"))

    # K6 mean time to detect (event time: second member's receipt minus first member's receipt)
    gaps = []
    for inc in session.scalars(select(Incident).where(Incident.status != "merged")):
        times = sorted(session.get(Complaint, m.complaint_id).received_at for m in incident_members(session, inc.id))
        if len(times) >= 2:
            gaps.append(times[1] - times[0])
    kpis.append(_kpi(
        "K6", "Mean time to detect", "down",
        "mean(time the incident could first form (2nd linked complaint) - time of the 1st complaint)",
        "all incidents", value=_hours(sum(gaps, timedelta()) / len(gaps)) if gaps else None, unit="hours",
        numerator=len(gaps), denominator=len(gaps),
        extra={"median": _hours(median(gaps)) if gaps else None}, caveat="measured on complaint receipt times"))

    # K7 acknowledgement
    acked = list(session.scalars(select(Complaint).where(Complaint.acknowledged_at.is_not(None))))
    d7 = [c.acknowledged_at - c.received_at for c in acked]
    kpis.append(_kpi(
        "K7", "Mean time to acknowledge", "down", "mean(acknowledged - received)", "all acknowledged complaints",
        value=_hours(sum(d7, timedelta()) / len(d7)) if d7 else None, unit="hours", numerator=len(d7),
        denominator=len(d7) or None,
        caveat=WALL_CLOCK_NOTE if d7 else "no complaint acknowledged yet"))

    # K8 remedy offer
    offered = {}
    for ev in session.scalars(select(AuditEvent).where(AuditEvent.action == "remedy.advance").order_by(AuditEvent.id)):
        if (ev.after or {}).get("status") == "offered":
            offered.setdefault(ev.entity.split(":", 1)[1], ev.at)
    d8 = []
    for rid, at in offered.items():
        r = session.get(Resolution, rid)
        if r and r.complaint_id:
            d8.append(at - session.get(Complaint, r.complaint_id).received_at)
    kpis.append(_kpi(
        "K8", "Mean time to remedy offer", "down", "mean(offered - received)", "all offered remedies",
        value=_hours(sum(d8, timedelta()) / len(d8)) if d8 else None, unit="hours", numerator=len(d8),
        denominator=len(d8) or None, caveat=WALL_CLOCK_NOTE if d8 else "no remedy offered yet"))

    # K9, K10, K19 from incident history
    tt = _transition_times(session)
    d9 = [t["containment"] - t["investigating"] for t in tt.values() if "containment" in t and "investigating" in t]
    d10 = [t["cause_verified"] - t["investigating"] for t in tt.values()
           if "cause_verified" in t and "investigating" in t]
    kpis.append(_kpi("K9", "Mean time to contain", "down", "mean(containment approved - incident confirmed)",
                     "all incidents", value=_hours(sum(d9, timedelta()) / len(d9)) if d9 else None, unit="hours",
                     numerator=len(d9), denominator=len(d9) or None,
                     caveat="no incident has reached containment" if not d9 else None))
    kpis.append(_kpi("K10", "Mean time to verified root cause", "down", "mean(cause verified - incident confirmed)",
                     "all incidents", value=_hours(sum(d10, timedelta()) / len(d10)) if d10 else None, unit="hours",
                     numerator=len(d10), denominator=len(d10) or None,
                     caveat="no incident has a verified cause" if not d10 else None))
    d19 = []
    for iid, t in tt.items():
        if "investigating" in t:
            first = session.scalar(select(func.min(CheckTask.completed_at)).where(
                CheckTask.incident_id == iid, CheckTask.completed_at.is_not(None)))
            if first:
                d19.append(first - t["investigating"])
    kpis.append(_kpi("K19", "Time to first check completed", "down", "mean(first task done - incident confirmed)",
                     "all incidents", value=_hours(sum(d19, timedelta()) / len(d19)) if d19 else None, unit="hours",
                     numerator=len(d19), denominator=len(d19) or None,
                     caveat=None if d19 else "no check has been completed yet"))

    # K11 root-cause verification rate
    closed = list(session.scalars(select(Incident).where(Incident.status == "closed")))
    with_cause = [i for i in closed if "cause_verified" in tt.get(i.id, {})]
    kpis.append(_kpi("K11", "Root-cause verification rate", "up", "incidents closed with a verified cause / incidents closed",
                     "all incidents", value=round(len(with_cause) / len(closed), 4) if closed else None, unit="share",
                     numerator=len(with_cause), denominator=len(closed),
                     caveat=None if closed else "no incident closed yet"))

    # K12 batch traceability coverage
    confirmed = session.scalar(select(func.count(func.distinct(ComplaintBatchLink.complaint_id))).where(
        ComplaintBatchLink.status == "confirmed")) or 0
    listed = session.scalar(select(func.count(func.distinct(ComplaintBatchLink.complaint_id))).where(
        ComplaintBatchLink.status.in_(("confirmed", "candidate")))) or 0
    total = session.scalar(select(func.count()).select_from(Complaint)) or 0
    kpis.append(_kpi("K12", "Batch traceability coverage", "up", "complaints with a confirmed batch / complaints",
                     "all complaints", value=round(confirmed / total, 4) if total else None, unit="share",
                     numerator=confirmed, denominator=total,
                     extra={"confirmed_or_candidate_share": round(listed / total, 4) if total else None,
                            "confirmed_or_candidate": listed}))

    # K14 false incident rate
    n_inc = session.scalar(select(func.count()).select_from(Incident)) or 0
    n_dis = session.scalar(select(func.count()).select_from(Incident).where(Incident.status == "dismissed")) or 0
    kpis.append(_kpi("K14", "False incident rate", "down", "candidate incidents dismissed as unrelated / candidate incidents",
                     "all incidents", value=round(n_dis / n_inc, 4) if n_inc else None, unit="share",
                     numerator=n_dis, denominator=n_inc, caveat=None if n_inc else "no incidents yet"))

    # K17 data completeness
    dq = session.scalar(select(func.avg(Complaint.dq_score)).where(Complaint.dq_score.is_not(None)))
    with_batch = session.scalar(select(func.count()).select_from(Complaint).where(
        Complaint.reported_batch_text.is_not(None), Complaint.reported_batch_text != "")) or 0
    kpis.append(_kpi("K17", "Data completeness", "up", "mean DQ score; share of complaints with a reported batch",
                     "all complaints", value=round(dq, 4) if dq is not None else None, unit="score 0-1",
                     numerator=with_batch, denominator=total,
                     extra={"reported_batch_share": round(with_batch / total, 4) if total else None}))
    return {"period": period, "months": months, "kpis": kpis,
            "note": "A fall in raw complaint counts alone is not a success measure; K1 and K3 show their denominators."}
