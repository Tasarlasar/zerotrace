"""CAPA records, prior-failure warning and effectiveness review (FR-060, FR-061, FR-062)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from rapidfuzz import fuzz
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import ValidationFailed
from zerotrace.investigation import state as sm
from zerotrace.models import (
    Capa,
    Complaint,
    Incident,
    IncidentComplaint,
    ShipmentVolume,
)

REQUIRED = ("description", "owner", "due", "rationale", "scope", "verification_method",
            "effectiveness_review_date")
SIMILARITY = 70


class PriorActionIneffective(ValidationFailed):
    code = "prior_action_ineffective"


def similar_failed_actions(session: Session, description: str, limit: int = 5) -> list[dict]:
    """Earlier actions that were recorded as ineffective and read like this one (FR-062)."""
    found = []
    for c in session.scalars(select(Capa).where(Capa.effectiveness == "ineffective")):
        s = fuzz.token_sort_ratio(description, c.description)
        if s >= SIMILARITY:
            found.append({"source": f"capa:{c.id}", "action": c.description, "similarity": round(s, 1),
                          "incident_id": c.incident_id})
    q = select(Complaint).where(Complaint.action_effective.is_(False),
                                Complaint.corrective_action_text.is_not(None))
    for c in session.scalars(q):
        s = fuzz.token_sort_ratio(description, c.corrective_action_text)
        if s >= SIMILARITY:
            found.append({"source": f"complaint:{c.id}", "action": c.corrective_action_text,
                          "similarity": round(s, 1), "root_cause": c.root_cause_text})
    return sorted(found, key=lambda x: -x["similarity"])[:limit]


def create_capa(session: Session, incident_id: str, spec: dict, actor: str, role: str,
                acknowledge_prior_failures: bool = False) -> Capa:
    rbac.assert_permitted(role, "capa.write")
    missing = [k for k in REQUIRED if not spec.get(k)]
    if missing:
        raise ValidationFailed(f"CAPA needs {missing}", {"missing": missing})
    prior = similar_failed_actions(session, spec["description"])
    if prior and not acknowledge_prior_failures:
        raise PriorActionIneffective(
            "a similar action was recorded as ineffective; review it and confirm to save",
            {"prior": prior})
    c = Capa(incident_id=incident_id, description=spec["description"], owner=spec["owner"],
             due=spec["due"], scope=spec["scope"], verification_method=spec["verification_method"],
             effectiveness_review_date=spec["effectiveness_review_date"], rationale=spec["rationale"],
             hypothesis_id=spec.get("hypothesis_id"), status="proposed", source_system="zerotrace")
    session.add(c)
    audit.record(session, actor, "capa.create", f"incident:{incident_id}", None,
                 {"description": c.description, "prior_failures_acknowledged": bool(prior)})
    session.flush()
    return c


def approve_capa(session: Session, capa_id: str, actor: str, role: str, reason: str) -> Capa:
    rbac.assert_permitted(role, "capa.approve")
    c = session.get(Capa, capa_id)
    if c is None or c.status != "proposed":
        raise ValidationFailed("only a proposed CAPA can be approved")
    c.status, c.approved_by = "approved", actor
    audit.record(session, actor, "capa.approve", f"capa:{c.id}", {"status": "proposed"},
                 {"status": "approved", "reason": reason})
    inc = session.get(Incident, c.incident_id)
    if inc.status == "cause_verified":
        sm.transition(session, inc.id, "actions_in_progress", actor, role, f"CAPA approved: {reason}")
    return c


def verify_actions(session: Session, capa_id: str, actor: str, role: str, note: str) -> Capa:
    rbac.assert_permitted(role, "capa.approve")
    c = session.get(Capa, capa_id)
    if c is None or c.status != "approved":
        raise ValidationFailed("only an approved CAPA can have its actions verified")
    if not note.strip():
        raise ValidationFailed("record how the actions were verified")
    c.status, c.verified_by = "verified", actor
    c.verified_at = datetime.now().replace(microsecond=0)
    audit.record(session, actor, "capa.verify_actions", f"capa:{c.id}", None, {"note": note})
    inc = session.get(Incident, c.incident_id)
    if inc.status == "actions_in_progress":
        capas = list(session.scalars(select(Capa).where(Capa.incident_id == inc.id,
                                                        Capa.status.in_(("approved", "verified")))))
        if all(x.status == "verified" for x in capas):
            sm.transition(session, inc.id, "monitoring", actor, role, f"actions verified: {note}")
    return c


# ----------------------------------------------------------------- effectiveness (FR-061)
def _units(session: Session, product_ids: set[str], start: datetime, end: datetime) -> float | None:
    """Units shipped in [start, end), prorating partial months. None when no volume row exists."""
    rows = list(session.scalars(select(ShipmentVolume).where(ShipmentVolume.product_id.in_(product_ids))))
    if not rows:
        return None
    total, seen = 0.0, False
    for r in rows:
        y, m = map(int, r.period.split("-"))
        ms = datetime(y, m, 1)
        me = datetime(y + (m == 12), (m % 12) + 1, 1)
        lo, hi = max(ms, start), min(me, end)
        if hi > lo:
            seen = True
            total += r.units * (hi - lo).total_seconds() / (me - ms).total_seconds()
    return total if seen else None


def effectiveness_numbers(session: Session, capa_id: str, as_of: datetime | None = None) -> dict:
    """Complaint count and rate for the affected products before and after the actions were
    verified. A missing volume gives a rate of None ("not normalisable"), never zero."""
    c = session.get(Capa, capa_id)
    if c.verified_at is None:
        raise ValidationFailed("actions are not verified yet")
    as_of = as_of or datetime.now(UTC).replace(tzinfo=None)
    end = min(c.effectiveness_review_date or as_of, as_of)
    after_days = max((end - c.verified_at).days, 0)
    if after_days == 0:
        raise ValidationFailed("the review window after verification has no days yet")
    start_before = c.verified_at - timedelta(days=after_days)
    prods = {x for (x,) in session.execute(
        select(Complaint.product_id).join(IncidentComplaint, IncidentComplaint.complaint_id == Complaint.id)
        .where(IncidentComplaint.incident_id == c.incident_id, Complaint.product_id.is_not(None)))}

    def window(a: datetime, b: datetime) -> dict:
        n = int(session.scalar(select(func.count(Complaint.id)).where(
            Complaint.product_id.in_(prods), Complaint.received_at >= a, Complaint.received_at < b)) or 0)
        u = _units(session, prods, a, b)
        return {"from": a.isoformat(), "to": b.isoformat(), "complaints": n,
                "units_shipped": None if u is None else round(u),
                "rate_per_1000_units": None if not u else round(1000 * n / u, 4)}

    before, after = window(start_before, c.verified_at), window(c.verified_at, end)
    note = None
    if before["rate_per_1000_units"] is None or after["rate_per_1000_units"] is None:
        note = "not normalisable: units shipped are missing for a window; counts only"
    return {"capa_id": c.id, "products": sorted(prods), "before": before, "after": after, "note": note}


def sign_off_effectiveness(session: Session, capa_id: str, verdict: str, actor: str, role: str,
                           numbers: dict) -> Capa:
    """"Effective" needs a person. The numbers shown to them are stored with the sign-off."""
    rbac.assert_permitted(role, "capa.approve")
    if verdict not in ("effective", "ineffective"):
        raise ValidationFailed("verdict must be effective or ineffective")
    c = session.get(Capa, capa_id)
    if c is None or c.status != "verified":
        raise ValidationFailed("verify the actions before the effectiveness review")
    c.effectiveness, c.effectiveness_numbers, c.effectiveness_signed_by = verdict, numbers, actor
    audit.record(session, actor, "capa.effectiveness", f"capa:{c.id}", None,
                 {"verdict": verdict, "numbers": numbers})
    return c
