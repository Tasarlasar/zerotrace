"""Human curation of incident membership: merge, split, remove (FR-023).

* Only roles holding `incident.write` (QM, QI) may curate, and every action needs a reason.
* Nothing is deleted. Rows that leave an incident keep their history with membership
  `removed`, `split_out` or `merged_out`; the audit log records who, what and why.
* A split or removal stores an exclusion per affected pair with the evidence signature that
  existed at the time. The engine does not regroup an excluded pair unless the pair now shows
  an identifier (shared batch, lot, run, line, supplier) that was not in that signature
  (a new evidence trigger). Merge is a human override and lifts the exclusions it contradicts.
"""
from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.correlation.incidents import _refresh_incident, incident_members
from zerotrace.correlation.scorer import ProfileBuilder, score_pair
from zerotrace.errors import ValidationFailed
from zerotrace.models import Complaint, Incident, IncidentComplaint, IncidentExclusion
from zerotrace.rbac import assert_permitted
from zerotrace.trace.scope import build_scope

LIVE = ("member", "pending_batch")
def evidence_signature(res: dict) -> list[str]:
    """Identifier evidence in a score result. Unconfirmed-candidate evidence is excluded: it
    is a guess, so it can neither justify nor lift an exclusion."""
    return sorted(f"{t['term']}:{code}" for t in res["terms"]
                  if t.get("shared") and not t.get("from_unconfirmed_candidates")
                  for code in t["shared"])
def _pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)
def _need(role: str, reason: str) -> str:
    assert_permitted(role, "incident.write")
    if not reason or not reason.strip():
        raise ValidationFailed("a reason is required")
    return reason.strip()
def _incident(session: Session, incident_id: str) -> Incident:
    inc = session.get(Incident, incident_id)
    if inc is None:
        raise ValidationFailed(f"incident {incident_id} not found")
    return inc
def _exclude(session: Session, builder: ProfileBuilder, cfg: dict, incident_id: str, a: Complaint,
             b: Complaint, action: str, reason: str, actor: str) -> None:
    x, y = _pair(a.id, b.id)
    sig = evidence_signature(score_pair(builder.build(a), builder.build(b), cfg))
    row = session.scalars(select(IncidentExclusion).where(
        IncidentExclusion.complaint_a_id == x, IncidentExclusion.complaint_b_id == y)).first()
    if row is None:
        session.add(IncidentExclusion(complaint_a_id=x, complaint_b_id=y, incident_id=incident_id,
                                      action=action, reason=reason, decided_by=actor, signature=sig))
    else:
        row.incident_id, row.action, row.reason = incident_id, action, reason
        row.decided_by, row.signature, row.active = actor, sig, True
def blocked_others(session: Session, complaint_id: str, results: dict[str, dict]) -> set[str]:
    """Complaints that `complaint_id` must not be grouped with right now: an active exclusion
    exists and the pair shows no evidence beyond what the decision was based on."""
    rows = session.scalars(select(IncidentExclusion).where(
        IncidentExclusion.active.is_(True),
        or_(IncidentExclusion.complaint_a_id == complaint_id,
            IncidentExclusion.complaint_b_id == complaint_id))).all()
    blocked: set[str] = set()
    for r in rows:
        other = r.complaint_b_id if r.complaint_a_id == complaint_id else r.complaint_a_id
        res = results.get(other)
        if res is None:
            blocked.add(other)
        elif not set(evidence_signature(res)) - set(r.signature):
            blocked.add(other)
    return blocked
def _row(session: Session, incident_id: str, complaint_id: str) -> IncidentComplaint | None:
    return session.scalars(select(IncidentComplaint).where(
        IncidentComplaint.incident_id == incident_id,
        IncidentComplaint.complaint_id == complaint_id)).first()
def _finish(session: Session, builder: ProfileBuilder, ids: list[str]) -> None:
    for iid in ids:
        inc = session.get(Incident, iid)
        if incident_members(session, iid):
            _refresh_incident(session, iid, builder)
        elif inc.status in ("candidate", "open", "investigating"):
            inc.status = "dismissed"          # no members left; history is kept
        build_scope(session, iid)
def remove_member(session: Session, incident_id: str, complaint_id: str, reason: str, actor: str,
                  role: str, builder: ProfileBuilder, cfg: dict) -> dict:
    reason = _need(role, reason)
    _incident(session, incident_id)
    row = _row(session, incident_id, complaint_id)
    if row is None or row.membership not in LIVE + ("watch",):
        raise ValidationFailed("complaint is not in this incident")
    c = session.get(Complaint, complaint_id)
    before = row.membership
    row.membership = "removed"
    row.explanation = {**(row.explanation or {}), "removed_by": actor, "removed_reason": reason}
    for m in incident_members(session, incident_id):
        if m.complaint_id != complaint_id:
            _exclude(session, builder, cfg, incident_id, c, session.get(Complaint, m.complaint_id),
                     "remove", reason, actor)
    audit.record(session, actor, "incident.remove_member", f"incident:{incident_id}",
                 {"complaint": c.source_id, "membership": before}, {"membership": "removed", "reason": reason})
    _finish(session, builder, [incident_id])
    return {"incident_id": incident_id, "removed": c.source_id}
def split_incident(session: Session, incident_id: str, complaint_ids: list[str], reason: str,
                   actor: str, role: str, builder: ProfileBuilder, cfg: dict) -> dict:
    """Move `complaint_ids` into a new incident. Both incidents keep full history."""
    reason = _need(role, reason)
    parent = _incident(session, incident_id)
    live = {m.complaint_id: m for m in incident_members(session, incident_id)}
    moving = list(dict.fromkeys(complaint_ids))
    if not moving or any(c not in live for c in moving):
        raise ValidationFailed("every complaint to split out must be a current member")
    staying = [c for c in live if c not in moving]
    if not staying:
        raise ValidationFailed("a split must leave at least one complaint in the original incident")
    child = Incident(title="Candidate incident (split)", status=parent.status, source_system="zerotrace")
    session.add(child)
    session.flush()
    for cid in moving:
        old = live[cid]
        session.add(IncidentComplaint(
            incident_id=child.id, complaint_id=cid, membership=old.membership, link_score=old.link_score,
            explanation={**(old.explanation or {}), "split_from": incident_id, "split_reason": reason},
            added_by=actor))
        old.membership = "split_out"
        old.explanation = {**(old.explanation or {}), "split_to": child.id, "split_reason": reason}
        for other in staying:
            _exclude(session, builder, cfg, incident_id, session.get(Complaint, cid),
                     session.get(Complaint, other), "split", reason, actor)
    audit.record(session, actor, "incident.split", f"incident:{incident_id}", None,
                 {"new_incident": child.id, "moved": [session.get(Complaint, c).source_id for c in moving],
                  "reason": reason})
    _finish(session, builder, [incident_id, child.id])
    return {"original": incident_id, "new_incident": child.id}
def merge_incidents(session: Session, target_id: str, source_id: str, reason: str, actor: str,
                    role: str, builder: ProfileBuilder) -> dict:
    """Move the source incident's members into the target. Overrides exclusions between them."""
    reason = _need(role, reason)
    if target_id == source_id:
        raise ValidationFailed("cannot merge an incident into itself")
    _incident(session, target_id)
    src = _incident(session, source_id)
    moved = incident_members(session, source_id)
    tgt_ids = {m.complaint_id for m in incident_members(session, target_id)}
    src_ids = {m.complaint_id for m in moved}
    for m in moved:
        mine = _row(session, target_id, m.complaint_id)
        if mine is None:
            session.add(IncidentComplaint(
                incident_id=target_id, complaint_id=m.complaint_id, membership=m.membership,
                link_score=m.link_score, added_by=actor,
                explanation={**(m.explanation or {}), "merged_from": source_id, "merge_reason": reason}))
        else:
            mine.membership = m.membership
        m.membership = "merged_out"
        m.explanation = {**(m.explanation or {}), "merged_into": target_id, "merge_reason": reason}
    lifted = 0
    for ex in session.scalars(select(IncidentExclusion).where(IncidentExclusion.active.is_(True))):
        ends = {ex.complaint_a_id, ex.complaint_b_id}
        if len(ends & src_ids) == 1 and len(ends & tgt_ids) == 1:   # pair spans the two incidents
            ex.active = False
            lifted += 1
    src.status = "merged"
    audit.record(session, actor, "incident.merge", f"incident:{target_id}", None,
                 {"source": source_id, "moved": len(moved), "exclusions_lifted": lifted, "reason": reason})
    _finish(session, builder, [target_id, source_id])
    return {"target": target_id, "source": source_id, "moved": len(moved), "exclusions_lifted": lifted}
