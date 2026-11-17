"""Similar closed incidents with verified causes (FR-046).

Score = 0.5 * best cosine to any member complaint + 0.5 * share of the query's categories that the
incident also shows. Both parts are returned so a reader can see why an incident ranked.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.correlation.incidents import incident_members
from zerotrace.incident_facts import incident_facts
from zerotrace.investigation import state as sm
from zerotrace.models import Incident, IncidentComplaint
from zerotrace.nlp.rules import keyword_hits

KNOWN_CAUSE = ("cause_verified", "actions_in_progress", "monitoring", "closed")


def similar_incidents(session: Session, text: str, models, k: int = 3) -> list[dict]:
    vec = models.provider.embed([text])[0]
    neighbours = models.index.top_k(vec, k=400)
    best: dict[str, float] = {}
    for cid, sim in neighbours:
        for m in session.scalars(select(IncidentComplaint).where(
                IncidentComplaint.complaint_id == cid, IncidentComplaint.membership.in_(("member", "pending_batch")))):
            best[m.incident_id] = max(best.get(m.incident_id, -1.0), sim)
    q_cats = set(keyword_hits(text, models.rules))
    pred = models.classifier.predict([text])[0]
    if pred.confidence >= models.tax.review_threshold:
        q_cats.add(pred.primary)
    out = []
    for inc in session.scalars(select(Incident).where(Incident.status.in_(KNOWN_CAUSE))):
        if not sm.verified_hypotheses(session, inc.id):
            continue
        for m in incident_members(session, inc.id):     # members never reached by the top-k still count
            if inc.id not in best:
                v = models.index.vector(m.complaint_id)
                if v is not None:
                    best[inc.id] = max(best.get(inc.id, -1.0), float(v @ vec))
        cats = set(incident_facts(session, inc.id, models.tax, models.rules)["categories"])
        overlap = len(q_cats & cats) / len(q_cats) if q_cats else 0.0
        cos = max(best.get(inc.id, 0.0), 0.0)
        verified = sm.verified_hypotheses(session, inc.id)[0]
        out.append({"incident_id": inc.id, "title": inc.title, "score": round(0.5 * cos + 0.5 * overlap, 4),
                    "cosine": round(cos, 4), "category_overlap": round(overlap, 4),
                    "shared_categories": sorted(q_cats & cats),
                    "verified_cause": verified.verification_rationale or verified.statement,
                    "status": inc.status})
    return sorted(out, key=lambda r: (-r["score"], r["incident_id"]))[:k]
