"""Findings update the library, only through QM approval (TRD 8.5, FR-048; gate: nothing silent).

On closure with a verified cause, `on_closure` queues proposals:
  (a) raise the yield of checks that found the cause,
  (b) a new check when no approved check carries this cause's key,
  (c) lower the priority of a check that has found nothing in over 20 uses.
Nothing changes in the library until a QM approves the task.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import ValidationFailed
from zerotrace.incident_facts import incident_facts
from zerotrace.investigation import state as sm
from zerotrace.models import ApprovalTask, CheckTask, CheckTemplate, Evidence, EvidenceLink

LOW_YIELD_USES = 20


def cause_key(session: Session, hypothesis) -> tuple[str, list[str]]:
    kinds = sorted({session.get(Evidence, lk.evidence_id).source_kind for lk in session.scalars(
        select(EvidenceLink).where(EvidenceLink.hypothesis_id == hypothesis.id,
                                   EvidenceLink.direction == "supports"))} - {"complaint"})
    return f"{hypothesis.domain}:{'+'.join(kinds)}", kinds


def _title(domain: str, kinds: list[str], categories: list[str], statement: str) -> str:
    if domain == "supplier_change_control" and "supplier_change_notice" in kinds:
        word = "Residue test" if "contamination" in categories else "Retest of the changed attribute"
        return f"{word} on incoming lots after supplier change notice"
    return f"Verify control of {domain.replace('_', ' ')} (from verified cause: {statement[:80]})"


def on_closure(session: Session, incident_id: str, actor: str = "system") -> list[ApprovalTask]:
    verified = sm.verified_hypotheses(session, incident_id)
    if not verified:
        return []
    made: list[ApprovalTask] = []
    h = verified[0]
    done = list(session.scalars(select(CheckTask).where(
        CheckTask.incident_id == incident_id, CheckTask.kind == "check", CheckTask.status == "done",
        CheckTask.outcome.in_(("finding", "no_finding")))))
    templates = {t.id: t for t in session.scalars(select(CheckTemplate))}
    changes = []
    for t in done:
        tpl = templates.get(t.template_id)
        if tpl is None:
            continue
        found = 1 if (t.outcome == "finding" and t.hypothesis_id == h.id) else 0
        changes.append({"code": tpl.code, "uses": 1, "found": found})
    if changes:
        made.append(_task(session, incident_id, "library_yield",
                          f"Update yield of {len(changes)} check(s) after verified cause", {"changes": changes}))
    lowered = []
    for c in changes:
        tpl = next(t for t in templates.values() if t.code == c["code"])
        if tpl.uses + c["uses"] > LOW_YIELD_USES and tpl.found + c["found"] == 0:
            lowered.append(tpl.code)
    if lowered:
        made.append(_task(session, incident_id, "library_lower_priority",
                          "Lower priority of checks that found nothing in over 20 uses", {"codes": lowered}))
    key, kinds = cause_key(session, h)
    if not session.scalars(select(CheckTemplate.id).where(
            CheckTemplate.cause_key == key, CheckTemplate.status == "approved")).first():
        facts = incident_facts(session, incident_id)
        n = session.scalars(select(CheckTemplate).where(CheckTemplate.code.like("CHK-L-%"))).all()
        code = f"CHK-L-{len(n) + 1:03d}"
        title = _title(h.domain or "other", kinds, facts["categories"], h.statement)
        tpl = CheckTemplate(
            code=code, domain=h.domain or "cross_cutting", title=title, status="proposed",
            owner_role="QI", evidence_required="Test report or record named in the check",
            expected_result="Result within specification or change assessed", effort=0.5,
            symptoms={**{c: 1.0 for c in facts["categories"]}, "*": 0.3},
            scope_entities=["supplier", "material_lot"] if h.domain == "supplier_change_control" else ["production_run"],
            why=f"Proposed from verified cause of incident {incident_id}: {h.statement}",
            source=f"from incident {incident_id}", cause_key=key, yield_prior=0.5,
            applicability={"when": {"fact": "shared_supplier"} if h.domain == "supplier_change_control" else None,
                           "why_if": []}, source_system="zerotrace")
        session.add(tpl)
        session.flush()
        made.append(_task(session, incident_id, "library_new_check", f"Add check: {title}",
                          {"template_code": code, "title": title, "cause_key": key,
                           "evidence_kinds": kinds, "from_hypothesis": h.id}))
    return made


def _task(session: Session, incident_id: str, kind: str, summary: str, payload: dict) -> ApprovalTask:
    t = ApprovalTask(incident_id=incident_id, kind=kind, status="pending", assigned_role="QM",
                     summary=summary, payload=payload, source_system="zerotrace")
    session.add(t)
    session.flush()
    return t


def decide_proposal(session: Session, task_id: str, approve: bool, actor: str, role: str,
                    reason: str) -> ApprovalTask:
    rbac.assert_permitted(role, "library.approve")
    t = session.get(ApprovalTask, task_id)
    if t is None or not t.kind.startswith("library_"):
        raise ValidationFailed("not a library proposal")
    if t.status != "pending":
        raise ValidationFailed(f"proposal already {t.status}")
    if not reason.strip():
        raise ValidationFailed("a reason is required")
    p = t.payload or {}
    if approve:
        if t.kind == "library_yield":
            for c in p["changes"]:
                tpl = session.scalars(select(CheckTemplate).where(CheckTemplate.code == c["code"])).one()
                tpl.uses += c["uses"]
                tpl.found += c["found"]
        elif t.kind == "library_new_check":
            tpl = session.scalars(select(CheckTemplate).where(CheckTemplate.code == p["template_code"])).one()
            tpl.status = "approved"
        elif t.kind == "library_lower_priority":
            for code in p["codes"]:
                tpl = session.scalars(select(CheckTemplate).where(CheckTemplate.code == code)).one()
                tpl.yield_prior = round(tpl.yield_prior * 0.5, 4)
    elif t.kind == "library_new_check":
        session.scalars(select(CheckTemplate).where(CheckTemplate.code == p["template_code"])).one().status = "rejected"
    t.status = "approved" if approve else "rejected"
    t.decided_by, t.decision_reason = actor, reason
    t.decided_at = datetime.now().replace(microsecond=0)
    audit.record(session, actor, "library.decide", f"approval_task:{t.id}", {"status": "pending"},
                 {"status": t.status, "kind": t.kind, "reason": reason})
    return t
