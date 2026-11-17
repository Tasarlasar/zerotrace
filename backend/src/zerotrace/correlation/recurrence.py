"""Possible-recurrence detection against closed incidents (FR-027, TRD 6.3).

A complaint is flagged when it overlaps the scope of a closed incident (shared firm batch, lot,
run, line or supplier with one of its confirmed members), scores at least
`recurrence.threshold` against that member, and arrived after the incident's last complaint.
Text and category alone never flag. The flag links the incident's CAPA records when any exist.
It is a hypothesis for a human: the engine never reopens an incident or changes a status
("the system can only add Monitoring recurrence flags").
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.correlation.curation import evidence_signature
from zerotrace.correlation.scorer import ProfileBuilder, score_pair
from zerotrace.models import Capa, Complaint, Incident, IncidentComplaint, RecurrenceFlag

CLOSED_STATES = ("closed", "monitoring")
def detect_recurrence(session: Session, c: Complaint, builder: ProfileBuilder, cfg: dict,
                      actor: str = "system") -> list[RecurrenceFlag]:
    threshold = cfg["recurrence"]["threshold"]
    me = builder.build(c)
    if not me.has_firm:                      # no firm identifiers, so no scope evidence
        return []
    flags: list[RecurrenceFlag] = []
    for inc in session.scalars(select(Incident).where(Incident.status.in_(CLOSED_STATES))):
        members = [session.get(Complaint, m.complaint_id) for m in session.scalars(
            select(IncidentComplaint).where(IncidentComplaint.incident_id == inc.id,
                                            IncidentComplaint.membership == "member"))]
        if not members or any(m.id == c.id for m in members):
            continue
        if c.received_at <= max(m.received_at for m in members):
            continue
        best = None
        for m in members:
            p = builder.build(m)
            if not p.has_firm:
                continue
            res = score_pair(me, p, cfg)
            if evidence_signature(res) and (best is None or res["score"] > best[0]["score"]):
                best = (res, m)
        if best is None or best[0]["score"] < threshold:
            continue
        res, matched = best
        capas = session.scalars(select(Capa).where(Capa.incident_id == inc.id)
                                .order_by(Capa.created_at)).all()
        flag = session.scalars(select(RecurrenceFlag).where(
            RecurrenceFlag.complaint_id == c.id, RecurrenceFlag.incident_id == inc.id)).first()
        expl = {"matched_complaint": matched.source_id, "score": res["score"],
                "summary": res["summary"], "terms": res["terms"],
                "capa_ids": [x.id for x in capas],
                "note": "possible recurrence: a hypothesis for review, not a verified repeat"
                        + ("" if capas else "; no CAPA on record for the closed incident")}
        if flag is None:
            flag = RecurrenceFlag(complaint_id=c.id, incident_id=inc.id, score=res["score"],
                                  capa_id=capas[-1].id if capas else None, explanation=expl)
            session.add(flag)
            audit.record(session, actor, "recurrence.flag", f"incident:{inc.id}", None,
                         {"complaint": c.source_id, "score": res["score"], "summary": res["summary"]})
        else:
            flag.score, flag.explanation = res["score"], expl
        flags.append(flag)
    session.flush()
    return flags
