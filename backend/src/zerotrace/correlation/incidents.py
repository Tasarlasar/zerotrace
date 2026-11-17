"""Candidate-incident discovery (FR-020, FR-022, TRD D3).

Rules (hard gates):
* A complaint joins an incident only if its pairwise score with a *firm* member reaches the
  incident threshold. Scores below it but above the watch threshold create watch links only.
* If two incidents both qualify and their scores are within `ambiguity_margin`, the complaint
  is attached to neither (watch links to both, flagged ambiguous). Nothing is chosen silently.
* A member whose link rests on unconfirmed candidate batches is `pending_batch`. Pending
  members are never used as anchors, so uncertain evidence cannot pull in further complaints.
* Every link stores its itemised explanation and points at the two source complaints.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.correlation.scorer import Profile, ProfileBuilder, score_pair
from zerotrace.models import Complaint, ComplaintLink, Incident, IncidentComplaint

OPEN_STATES = ("candidate", "open", "triage", "investigating", "containment", "cause_proposed")
HISTORY = ("removed", "split_out", "merged_out")   # rows kept after human curation (FR-023)


@dataclass
class Outcome:
    complaint_id: str
    action: str            # created | attached | pending_batch | watch | ambiguous | none | refreshed
    incident_id: str | None = None
    links: list[dict] = field(default_factory=list)
    ambiguous_incidents: list[str] = field(default_factory=list)


def _ordered(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def _persist_link(session: Session, a: Complaint, b: Complaint, res: dict, cfg: dict) -> str | None:
    if res["score"] < cfg["watch_threshold"]:
        existing = session.scalars(select(ComplaintLink).where(
            ComplaintLink.complaint_a_id == _ordered(a.id, b.id)[0],
            ComplaintLink.complaint_b_id == _ordered(a.id, b.id)[1])).first()
        if existing is not None:
            session.delete(existing)
        return None
    kind = "incident" if res["score"] >= cfg["incident_threshold"] else "watch"
    x, y = _ordered(a.id, b.id)
    link = session.scalars(select(ComplaintLink).where(
        ComplaintLink.complaint_a_id == x, ComplaintLink.complaint_b_id == y)).first()
    if link is None:
        link = ComplaintLink(complaint_a_id=x, complaint_b_id=y, score=res["score"], kind=kind,
                             explanation=res, config_version=cfg.get("_version"))
        session.add(link)
    else:
        link.score, link.kind, link.explanation = res["score"], kind, res
        link.config_version = cfg.get("_version")
    return kind


def memberships(session: Session, complaint_id: str) -> list[IncidentComplaint]:
    return list(session.scalars(select(IncidentComplaint).where(
        IncidentComplaint.complaint_id == complaint_id,
        IncidentComplaint.membership.in_(("member", "pending_batch")))))


def open_incident_ids(session: Session) -> set[str]:
    return set(session.scalars(select(Incident.id).where(Incident.status.in_(OPEN_STATES))))


def _set_membership(session: Session, incident_id: str, complaint_id: str, membership: str,
                    score: float, explanation: dict, actor: str) -> IncidentComplaint:
    row = session.scalars(select(IncidentComplaint).where(
        IncidentComplaint.incident_id == incident_id,
        IncidentComplaint.complaint_id == complaint_id)).first()
    if row is None:
        row = IncidentComplaint(incident_id=incident_id, complaint_id=complaint_id,
                                membership=membership, link_score=score,
                                explanation=explanation, added_by=actor)
        session.add(row)
    elif row.membership in HISTORY and membership == "watch":
        pass                                       # a watch link never overwrites curated history
    else:
        row.membership, row.link_score, row.explanation = membership, score, explanation
    return row


def correlate_complaint(session: Session, c: Complaint, builder: ProfileBuilder, cfg: dict,
                        actor: str = "system") -> Outcome:
    me = builder.build(c)
    lo = c.received_at - timedelta(days=cfg["window_days"])
    hi = c.received_at + timedelta(days=cfg["window_days"])
    others = list(session.scalars(select(Complaint).where(
        Complaint.id != c.id, Complaint.received_at >= lo, Complaint.received_at <= hi)))
    results: dict[str, dict] = {}
    for o in others:
        res = score_pair(me, builder.build(o), cfg)
        kind = _persist_link(session, c, o, res, cfg)
        if kind:
            results[o.id] = res
    from zerotrace.correlation.curation import blocked_others
    for other_id in blocked_others(session, c.id, results):   # human split/remove decisions (FR-023)
        results.pop(other_id, None)
    out = Outcome(c.id, "none", links=[
        {"with": r["complaint_b"] if r["complaint_a"] == c.source_id else r["complaint_a"],
         "score": r["score"], "summary": r["summary"]} for r in results.values()])

    mine = memberships(session, c.id)
    open_ids = open_incident_ids(session)
    current = [m for m in mine if m.incident_id in open_ids]
    if current:                                   # already placed (possibly by a human): refresh only
        m = current[0]
        anchors = _anchor_ids(session, m.incident_id) - {c.id}
        best = max((results[a] for a in anchors if a in results), key=lambda r: r["score"], default=None)
        if best is not None:
            m.link_score, m.explanation = best["score"], best
        out.action, out.incident_id = "refreshed", m.incident_id
        _refresh_incident(session, m.incident_id, builder)
        return out

    # score against each open incident through its firm members
    by_incident: dict[str, tuple[float, dict]] = {}
    for iid in open_ids:
        anchors = _anchor_ids(session, iid)
        cands = [(results[a], a) for a in anchors if a in results]
        if cands:
            best = max(cands, key=lambda t: t[0]["score"])[0]
            by_incident[iid] = (best["score"], best)
    for iid, (sc, r) in list(by_incident.items()):     # dominant-entity agreement (TRD D3 revision)
        if sc < cfg["incident_threshold"]:
            continue
        dom = dominant_entities(session, iid, builder)
        if dom and not (dom["entities"] & _entity_ids(me)):
            by_incident[iid] = (sc, {**r, "dominant_entity_check": {
                "passed": False, "incident_dominant": dom["codes"], "shared_by": dom["count"],
                "note": "clears the score threshold but does not share the incident's dominant "
                        "entity; kept as a watch link for human review (merge if it belongs)"}})
        elif dom:
            by_incident[iid] = (sc, {**r, "dominant_entity_check": {
                "passed": True, "incident_dominant": dom["codes"], "shared_by": dom["count"]}})
    qualifying = sorted(((s, iid, r) for iid, (s, r) in by_incident.items()
                         if s >= cfg["incident_threshold"]
                         and r.get("dominant_entity_check", {}).get("passed", True)),
                        key=lambda t: -t[0])
    if len(qualifying) >= 2 and qualifying[0][0] - qualifying[1][0] < cfg["ambiguity_margin"]:
        for s, iid, r in qualifying:
            _set_membership(session, iid, c.id, "watch", s,
                            {**r, "ambiguous_between": [q[1] for q in qualifying],
                             "note": "two incidents qualify within the ambiguity margin; "
                                     "not attached; needs a human decision"}, actor)
        out.action = "ambiguous"
        out.ambiguous_incidents = [q[1] for q in qualifying]
        return out
    if qualifying:
        s, iid, r = qualifying[0]
        pending = r["uses_unconfirmed_candidates"]
        _set_membership(session, iid, c.id, "pending_batch" if pending else "member", s, r, actor)
        audit.record(session, actor, "incident.attach", f"incident:{iid}", None,
                     {"complaint": c.source_id, "score": s, "pending_batch": pending,
                      "explanation": r["summary"]})
        converge(session, iid, builder, actor)
        _refresh_incident(session, iid, builder)
        out.action, out.incident_id = ("pending_batch" if pending else "attached"), iid
        for s2, iid2, r2 in qualifying[1:]:
            _set_membership(session, iid2, c.id, "watch", s2, r2, actor)
        return out

    # no incident qualifies: group with unattached complaints that clear the threshold
    placed: set[str] = set()
    for iid in open_ids:
        placed |= {m.complaint_id for m in session.scalars(select(IncidentComplaint).where(
            IncidentComplaint.incident_id == iid,
            IncidentComplaint.membership.in_(("member", "pending_batch"))))}
    rejected = {iid for iid, (_, r) in by_incident.items()
                if not r.get("dominant_entity_check", {}).get("passed", True)}
    for iid in rejected:                          # do not regroup it around the incident's members
        placed |= _anchor_ids(session, iid)
    group = [(o, results[o.id]) for o in others
             if o.id in results and o.id not in placed
             and results[o.id]["score"] >= cfg["incident_threshold"]]
    if len(group) + 1 >= cfg["min_component_size"] and group:
        inc = Incident(title="Candidate incident", status="candidate", source_system="zerotrace")
        session.add(inc)
        session.flush()
        for o, r in group:
            _set_membership(session, inc.id, o.id, "pending_batch" if _pending(builder.build(o), r)
                            else "member", r["score"], r, actor)
        best_c = max(group, key=lambda t: t[1]["score"])[1]
        _set_membership(session, inc.id, c.id, "pending_batch" if _pending(me, best_c) else "member",
                        best_c["score"], best_c, actor)
        audit.record(session, actor, "incident.create", f"incident:{inc.id}", None,
                     {"members": [c.source_id] + [o.source_id for o, _ in group],
                      "explanation": best_c["summary"], "config_version": cfg.get("_version")})
        _refresh_incident(session, inc.id, builder)
        out.action, out.incident_id = "created", inc.id
        return out

    # watch links only
    for iid, (s, r) in by_incident.items():
        if s >= cfg["watch_threshold"]:
            _set_membership(session, iid, c.id, "watch", s, r, actor)
            out.action = "watch"
            out.incident_id = out.incident_id or iid
    return out


DOMINANT_KINDS = ("batch", "lot", "run")
def _entity_ids(p) -> set[str]:
    """Batch, lot and run ids in a profile: firm ones, or unconfirmed candidates if none."""
    sets = [getattr(p, "firm", None) or {}] + [c for _, c in getattr(p, "cand", [])]
    return {i for st in sets for k in DOMINANT_KINDS for i in st.get(k, {})}
def _voters(session: Session, incident_id: str, builder: ProfileBuilder) -> list:
    """Firm members that vote on the dominant entity: those sharing a batch or production run
    with another firm member. A member linked only through one material lot is a hypothesis
    about that lot and does not vote, so it cannot pull the incident towards its own lot.
    If no member shares a batch or run, every firm member votes."""
    profs = [p for p in (builder.build(session.get(Complaint, cid))
                         for cid in sorted(_anchor_ids(session, incident_id)))
             if getattr(p, "has_firm", False) and getattr(p, "firm", None)]
    def unit(p):
        return set(p.firm.get("batch", {})) | set(p.firm.get("run", {}))
    core = [p for p in profs if any(unit(p) & unit(q) for q in profs if q is not p)]
    return core or profs
def dominant_entities(session: Session, incident_id: str, builder: ProfileBuilder) -> dict | None:
    """Batch/lot/run shared by the most voting members (at least 2; ties all count). None if
    there is none. A new complaint must share one of these to attach; otherwise it stays a
    watch link."""
    counts: dict[str, int] = {}
    codes: dict[str, str] = {}
    for p in _voters(session, incident_id, builder):
        for k in DOMINANT_KINDS:
            for i, code in p.firm.get(k, {}).items():
                counts[i] = counts.get(i, 0) + 1
                codes[i] = code
    top = max(counts.values(), default=0)
    if top < 2:
        return None
    ents = {i for i, n in counts.items() if n == top}
    return {"entities": ents, "codes": sorted(codes[i] for i in ents), "count": top}
def converge(session: Session, incident_id: str, builder: ProfileBuilder, actor: str) -> list[str]:
    """After the incident grows, re-check engine-added members against the current dominant
    entity. A member that no longer shares it becomes a watch link (audited, still visible for
    a human to merge back). Rows created or moved by a human (merge/split) are never touched."""
    dom = dominant_entities(session, incident_id, builder)
    if not dom:
        return []
    demoted = []
    for m in incident_members(session, incident_id):
        if any(k in (m.explanation or {}) for k in ("merged_from", "split_from")):
            continue
        c = session.get(Complaint, m.complaint_id)
        if dom["entities"] & _entity_ids(builder.build(c)):
            continue
        before = m.membership
        m.membership = "watch"
        m.explanation = {**(m.explanation or {}), "dominant_entity_check": {
            "passed": False, "incident_dominant": dom["codes"], "shared_by": dom["count"],
            "note": "demoted: the incident's dominant entity is now one this complaint does not "
                    "share; review and merge back if it belongs"}}
        audit.record(session, actor, "incident.demote_to_watch", f"incident:{incident_id}",
                     {"complaint": c.source_id, "membership": before},
                     {"membership": "watch", "dominant": dom["codes"]})
        demoted.append(c.source_id)
    return demoted
def _pending(p: Profile, res: dict) -> bool:
    return (not p.has_firm) and res["uses_unconfirmed_candidates"]


def _anchor_ids(session: Session, incident_id: str) -> set[str]:
    return {m.complaint_id for m in session.scalars(select(IncidentComplaint).where(
        IncidentComplaint.incident_id == incident_id, IncidentComplaint.membership == "member"))}


def _refresh_incident(session: Session, incident_id: str, builder: ProfileBuilder) -> None:
    """Retitle and recompute the novelty flag from the members."""
    inc = session.get(Incident, incident_id)
    members = session.scalars(select(IncidentComplaint).where(
        IncidentComplaint.incident_id == incident_id,
        IncidentComplaint.membership.in_(("member", "pending_batch")))).all()
    cs = [session.get(Complaint, m.complaint_id) for m in members]
    inc.novelty_flag = bool(cs) and sum(1 for c in cs if c.novelty_flag) * 2 >= len(cs)
    cats = [builder.build(c).category for c in cs]
    cat = max(set(filter(None, cats)), key=cats.count) if any(cats) else "unclassified"
    inc.title = f"Candidate incident: {cat.replace('_', ' ')} ({len(cs)} complaints)"


def incident_score(session: Session, incident_id: str) -> float | None:
    """Incident-level correlation score: mean of the members' best link scores (FR-021)."""
    rows = session.scalars(select(IncidentComplaint).where(
        IncidentComplaint.incident_id == incident_id,
        IncidentComplaint.membership.in_(("member", "pending_batch")),
        IncidentComplaint.link_score.is_not(None))).all()
    return round(sum(r.link_score for r in rows) / len(rows), 4) if rows else None


def incident_members(session: Session, incident_id: str, include_watch: bool = False) -> list[IncidentComplaint]:
    kinds = ("member", "pending_batch") + (("watch",) if include_watch else ())
    return list(session.scalars(select(IncidentComplaint).where(
        IncidentComplaint.incident_id == incident_id, IncidentComplaint.membership.in_(kinds))))


def refresh_after_human_decision(session: Session, complaint_id: str, builder: ProfileBuilder,
                                 cfg: dict, actor: str) -> None:
    """After a human confirms a batch, rescore the complaint against its incident. A pending
    member becomes a normal member only if the confirmed evidence clears the threshold;
    otherwise it is demoted to a watch link for review. Both outcomes are audited."""
    c = session.get(Complaint, complaint_id)
    builder.invalidate(complaint_id)
    me = builder.build(c)
    for m in list(session.scalars(select(IncidentComplaint).where(
            IncidentComplaint.complaint_id == complaint_id,
            IncidentComplaint.membership == "pending_batch"))):
        anchors = _anchor_ids(session, m.incident_id) - {complaint_id}
        scored = [score_pair(me, builder.build(session.get(Complaint, a)), cfg) for a in anchors]
        best = max(scored, key=lambda r: r["score"], default=None)
        before = {"membership": m.membership, "score": m.link_score}
        if best and best["score"] >= cfg["incident_threshold"]:
            m.membership, m.link_score, m.explanation = "member", best["score"], best
        else:
            m.membership = "watch"
            m.explanation = {**(best or {}), "note": "batch confirmed by a human but evidence "
                             "no longer meets the incident threshold; review"}
            m.link_score = best["score"] if best else None
        audit.record(session, actor, "incident.membership_after_confirmation",
                     f"incident:{m.incident_id}", before,
                     {"complaint": c.source_id, "membership": m.membership})
        _refresh_incident(session, m.incident_id, builder)
