"""Recurring-risk checklist per production line (FR-076, TRD D11).

Items come from two sources, both cited:
  * verified causes of past incidents whose scope includes a run on the line (a verified hypothesis
    that passed the evidence gate), worded from the incident's CAPA when one exists;
  * chronic product and category problems (FR-072) for products with recent batches on the line,
    paired with the library check that is most relevant to the category.
Order is a visible sum, not a model: 100 for a verified cause, plus the complaints behind the item.
A checklist is a draft until a QM publishes it. Only a published checklist can be ticked off.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.analytics.pareto import chronic, data_end
from zerotrace.errors import Conflict, ValidationFailed
from zerotrace.investigation import state as sm
from zerotrace.models import (
    Batch,
    Capa,
    Checklist,
    ChecklistItem,
    CheckTemplate,
    Incident,
    IncidentComplaint,
    IncidentScope,
    Line,
    Product,
    ProductionRun,
)

VERIFIED_WEIGHT = 100
ELIGIBLE_STATUS = ("cause_verified", "actions_in_progress", "monitoring", "closed")


def _line(session: Session, code: str) -> Line:
    line = session.scalars(select(Line).where(Line.code == code)).first()
    if line is None:
        raise ValidationFailed(f"unknown line {code!r}")
    return line


def _verified_items(session: Session, line: Line) -> list[dict]:
    run_ids = {r.id for r in session.scalars(select(ProductionRun).where(ProductionRun.line_id == line.id))}
    if not run_ids:
        return []
    inc_ids = {s.incident_id for s in session.scalars(select(IncidentScope).where(
        IncidentScope.entity_type == "production_run", IncidentScope.entity_id.in_(run_ids)))}
    items = []
    for inc in session.scalars(select(Incident).where(Incident.id.in_(inc_ids),
                                                      Incident.status.in_(ELIGIBLE_STATUS))):
        for h in sm.verified_hypotheses(session, inc.id):
            capa = session.scalars(select(Capa).where(Capa.hypothesis_id == h.id)).first()
            n = len(list(session.scalars(select(IncidentComplaint).where(
                IncidentComplaint.incident_id == inc.id, IncidentComplaint.membership == "member"))))
            items.append({"text": capa.description if capa else f"Re-check: {h.statement}",
                          "incident_id": inc.id, "basis": "verified", "check_code": None,
                          "ranking": {"verified_cause": True, "complaints": n,
                                      "score": VERIFIED_WEIGHT + n, "hypothesis_id": h.id,
                                      "incident_title": inc.title}})
    return items


def _template_for(session: Session, category: str) -> CheckTemplate | None:
    best, best_key = None, (-1.0, -1.0)
    for t in session.scalars(select(CheckTemplate).where(CheckTemplate.status == "approved")):
        rel = float((t.symptoms or {}).get(category, 0) or 0)
        if rel > 0 and (rel, t.yield_prior) > best_key:
            best, best_key = t, (rel, t.yield_prior)
    return best


def _chronic_items(session: Session, line: Line) -> list[dict]:
    end = data_end(session)
    if end is None:
        return []
    since = end - timedelta(days=365)
    on_line = {p.code for p in session.scalars(
        select(Product).join(Batch, Batch.product_id == Product.id)
        .join(ProductionRun, Batch.production_run_id == ProductionRun.id)
        .where(ProductionRun.line_id == line.id, Batch.produced_at >= since)).unique()}
    items = []
    for c in chronic(session, end=end, limit=200)["items"]:
        if c["product"] not in on_line:
            continue
        tpl = _template_for(session, c["category"])
        what = f"{tpl.code} {tpl.title}" if tpl else f"review the {c['category'].replace('_', ' ')} controls"
        items.append({
            "text": f"{what}: product {c['product']} has {c['complaints']} {c['category']} complaints "
                    f"in 12 months across {c['distinct_batches']} batches",
            "incident_id": None, "basis": "chronic", "check_code": tpl.code if tpl else None,
            "ranking": {"verified_cause": False, "complaints": c["complaints"], "score": c["complaints"],
                        "product": c["product"], "category": c["category"],
                        "first_complaint": c["first"].isoformat(), "last_complaint": c["last"].isoformat()}})
    return items


def generate(session: Session, line_code: str, actor: str, role: str,
             period: str | None = None, now: datetime | None = None) -> Checklist:
    rbac.assert_permitted(role, "incident.write")
    line = _line(session, line_code)
    period = period or (now or datetime.now()).strftime("%Y-%m")
    items = _verified_items(session, line) + _chronic_items(session, line)
    items.sort(key=lambda i: (-i["ranking"]["score"], i["text"]))
    old = session.scalars(select(Checklist).where(Checklist.line_id == line.id, Checklist.period == period,
                                                  Checklist.status == "draft")).first()
    if old is not None:
        for it in session.scalars(select(ChecklistItem).where(ChecklistItem.checklist_id == old.id)):
            session.delete(it)
        session.flush()
        session.delete(old)
        session.flush()
    cl = Checklist(line_id=line.id, period=period, status="draft", generated_by=actor)
    session.add(cl)
    session.flush()
    for n, i in enumerate(items, 1):
        session.add(ChecklistItem(checklist_id=cl.id, text=i["text"], citing_incident_id=i["incident_id"],
                                  rank=n, basis=i["basis"], check_code=i["check_code"], ranking=i["ranking"]))
    audit.record(session, actor, "checklist.generate", f"checklist:{cl.id}",
                 after={"line": line.code, "period": period, "items": len(items)})
    session.flush()
    return cl


def publish(session: Session, checklist_id: str, actor: str, role: str) -> Checklist:
    rbac.assert_permitted(role, "checklist.publish")
    cl = session.get(Checklist, checklist_id)
    if cl is None:
        raise ValidationFailed("unknown checklist")
    if cl.status != "draft":
        raise Conflict("only a draft can be published")
    if not session.scalars(select(ChecklistItem.id).where(ChecklistItem.checklist_id == cl.id)).first():
        raise ValidationFailed("an empty checklist cannot be published")
    cl.status, cl.approved_by, cl.approved_at = "published", actor, datetime.now()
    audit.record(session, actor, "checklist.publish", f"checklist:{cl.id}", before={"status": "draft"},
                 after={"status": "published", "approved_by": actor})
    session.flush()
    return cl


def mark_done(session: Session, item_id: str, actor: str, role: str, note: str) -> ChecklistItem:
    rbac.assert_permitted(role, "task.complete")
    if not (note or "").strip():
        raise ValidationFailed("a note is required to mark a checklist item done")
    it = session.get(ChecklistItem, item_id)
    if it is None:
        raise ValidationFailed("unknown checklist item")
    cl = session.get(Checklist, it.checklist_id)
    if cl.status != "published":
        raise Conflict("items can be ticked only after a QM publishes the checklist")
    it.done_by, it.done_at, it.done_note = actor, datetime.now(), note.strip()
    audit.record(session, actor, "checklist.item_done", f"checklist_item:{it.id}", after={"note": it.done_note})
    session.flush()
    return it


def view(session: Session, cl: Checklist) -> dict:
    line = session.get(Line, cl.line_id)
    rows = session.scalars(select(ChecklistItem).where(ChecklistItem.checklist_id == cl.id)
                           .order_by(ChecklistItem.rank))
    return {"id": cl.id, "line": line.code if line else None, "period": cl.period, "status": cl.status,
            "generated_by": cl.generated_by, "approved_by": cl.approved_by, "approved_at": cl.approved_at,
            "items": [{"id": i.id, "rank": i.rank, "text": i.text, "basis": i.basis,
                       "check_code": i.check_code, "source_incident_id": i.citing_incident_id,
                       "ranking": i.ranking, "done_by": i.done_by, "done_at": i.done_at,
                       "done_note": i.done_note} for i in rows]}
