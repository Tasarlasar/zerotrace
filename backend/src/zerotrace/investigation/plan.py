"""Ordered check plan for an incident (TRD 8.3, FR-040, FR-045, TRD 8.7).

Deterministic: the same incident facts and library produce the same plan. No LLM is involved.
priority = 0.4*symptom_relevance + 0.25*scope_proximity + 0.2*historical_yield + 0.15*low_effort.
Ties break by domain order, then check code. Novel incidents spanning more than one run get the
broad-sweep checks first (TRD 8.3 step 3; a single-run incident already has its upstream answer).
Every item carries a "why proposed" sentence taken from the rule that selected it.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import Conflict
from zerotrace.expr import RuleError, evaluate
from zerotrace.incident_facts import incident_facts
from zerotrace.investigation import hypotheses as hyp
from zerotrace.investigation.check_library import (
    active_templates,
    data_owners,
    domain_order,
    effective_yield,
    fill,
    sync_library,
)
from zerotrace.models import CheckTask, CheckTemplate, Hypothesis, Incident

W = {"symptom": 0.4, "scope": 0.25, "yield": 0.2, "effort": 0.15}
RUN_LEVEL = ("production_run", "line", "equipment")
DISCRIMINATING_BONUS = 0.2
# hypothesis domains the engine proposes as competing explanations (never as findings)
HYPOTHESIS_DOMAINS = {
    "materials": "A raw-material lot caused the defect (hypothesis, not verified).",
    "supplier_change_control": "An unrecorded supplier change caused the defect (hypothesis, not verified).",
    "equipment": "Equipment condition or a changeover caused the defect (hypothesis, not verified).",
    "process_parameters": "A process parameter excursion caused the defect (hypothesis, not verified).",
    "packaging": "A packaging component or packing step caused the defect (hypothesis, not verified).",
}


def symptom_relevance(symptoms: dict, categories: list[str]) -> float:
    base = float(symptoms.get("*", 0.2))
    if not categories:
        return base
    return max(float(symptoms.get(c, base)) for c in categories)


def scope_proximity(entities: list[str], facts: dict) -> float:
    """1.0 for the entity shared by the affected batches, 0.7 for any other entity in scope,
    0.2 for one that is not in scope, 0.3 when the check names no entity."""
    if not entities:
        return 0.3
    in_scope = set(facts["scope_types"])
    best = 0.0
    for e in entities:
        if e == "material_lot":
            v = 1.0 if facts["shared_lot"] else (0.7 if e in in_scope else 0.2)
        elif e == "supplier":
            v = 1.0 if facts["shared_supplier"] else (0.7 if e in in_scope else 0.2)
        elif e in RUN_LEVEL:
            v = (1.0 if facts["single_run"] else 0.7) if e in in_scope else 0.2
        else:
            v = 0.7 if e in in_scope else 0.2
        best = max(best, v)
    return best


def _why(t: CheckTemplate, facts: dict) -> str:
    for alt in (t.applicability or {}).get("why_if") or []:
        try:
            if evaluate(alt.get("when"), facts):
                return fill(alt["text"], facts)
        except RuleError:
            continue
    return fill(t.why or "Part of the standard library.", facts)


def _data_available(t: CheckTemplate, facts: dict) -> bool:
    ds = t.data_source
    return True if not ds or ds == "none" else bool(facts.get(f"data_{ds}", False))


def discriminating_domains(session: Session, incident_id: str) -> set[str]:
    """Domains of the leading hypotheses once any evidence exists (FR-045)."""
    ranked = [r for r in hyp.rank_hypotheses(session, incident_id) if r["state"] != "refuted"]
    if not ranked or not any(r["n_supporting"] or r["n_contradicting"] for r in ranked):
        return set()
    lead = ranked[0]
    out = {lead["domain"]}
    if len(ranked) > 1 and lead["score"] - ranked[1]["score"] < 1.0:
        out.add(ranked[1]["domain"])
    return out - {None}


def build_plan(session: Session, incident_id: str, discriminate: bool = False) -> dict:
    """Pure with respect to stored plan state: reads facts and the library, writes only the
    `rule_error` note on a template whose rule failed (shown to the QM)."""
    facts = incident_facts(session, incident_id)
    order = domain_order()
    owners = data_owners()
    lead_domains = discriminating_domains(session, incident_id) if discriminate else set()
    items, skipped = [], []
    templates = active_templates(session)
    for t in templates:
        try:
            ok = evaluate((t.applicability or {}).get("when"), facts)
            t.rule_error = None
        except RuleError as exc:
            t.rule_error = str(exc)
            skipped.append({"code": t.code, "error": str(exc)})
            continue
        if ok:
            items.append(_item(t, facts, order, owners, lead_domains))
    banner = None
    if not items:
        items = [_item(t, facts, order, owners, lead_domains) for t in templates
                 if t.domain == "cross_cutting"]
        banner = "No library match; add checks manually"
    key = lambda i: (-i["priority"], order.index(i["domain"]) if i["domain"] in order else 99, i["code"])  # noqa: E731
    items.sort(key=key)
    # A novel incident gets the broad sweep first, unless scope already narrows it to a single run:
    # then "do the batches share an upstream entity?" is answered (one run, one line).
    if facts["novel"] and not facts["single_run"] and not discriminate:
        sweep = [i for i in items if i["broad_sweep"]]
        items = sweep + [i for i in items if not i["broad_sweep"]]
    for n, it in enumerate(items, 1):
        it["rank"] = n
    return {"incident_id": incident_id, "items": items, "banner": banner, "skipped": skipped,
            "novel": facts["novel"], "facts": {k: facts[k] for k in (
                "categories", "shared_lots", "suppliers", "runs", "lines", "equipment", "scope_types")}}


def _item(t: CheckTemplate, facts: dict, order: list[str], owners: dict, lead_domains: set[str]) -> dict:
    sym = symptom_relevance(t.symptoms or {}, facts["categories"])
    prox = scope_proximity(t.scope_entities or [], facts)
    yld = effective_yield(t)
    terms = {"symptom": round(sym, 3), "scope": round(prox, 3), "yield": round(yld, 3),
             "effort": round(t.effort, 3)}
    prio = sum(W[k] * terms[k] for k in W)
    bonus = DISCRIMINATING_BONUS if t.domain in lead_domains else 0.0
    if bonus:
        terms["discriminating"] = bonus
    avail = _data_available(t, facts)
    return {"code": t.code, "template_id": t.id, "title": t.title, "domain": t.domain,
            "owner_role": t.owner_role, "evidence_required": t.evidence_required,
            "expected_result": t.expected_result, "why": _why(t, facts),
            "priority": round(prio + bonus, 4), "terms": terms, "broad_sweep": bool(t.broad_sweep),
            "data_available": avail, "data_source": t.data_source,
            "data_owner": owners.get(t.data_source or "", "data admin")}


def seed_competing_hypotheses(session: Session, incident_id: str, facts: dict) -> list[Hypothesis]:
    out = []
    for domain, statement in HYPOTHESIS_DOMAINS.items():
        if domain == "supplier_change_control" and not facts["shared_supplier"]:
            continue
        extra = ""
        if domain == "materials" and facts["shared_lots"]:
            extra = f" Lot(s) {', '.join(facts['shared_lots'])} are shared by the affected batches."
        if domain == "supplier_change_control" and facts["suppliers"]:
            extra = f" Supplier(s) {', '.join(facts['suppliers'])} appear upstream of the affected batches."
        out.append(hyp.seed_system_hypothesis(session, incident_id, statement + extra, domain))
    return out


def persist_plan(session: Session, incident_id: str, plan: dict, actor: str, version: int,
                 reorder_only: bool = False) -> list[CheckTask]:
    """Write the plan as tasks. A check already open or done on this incident is kept and re-ranked;
    open tasks no longer in the plan are marked superseded. Data gaps become one request per source."""
    hyps = {h.domain: h.id for h in session.scalars(select(Hypothesis).where(
        Hypothesis.incident_id == incident_id, Hypothesis.created_by == "system"))}
    existing = {t.template_id: t for t in session.scalars(select(CheckTask).where(
        CheckTask.incident_id == incident_id, CheckTask.kind == "check",
        CheckTask.status.notin_(("superseded",))))}
    keep = set()
    out = []
    for it in plan["items"]:
        task = existing.get(it["template_id"])
        if task is None:
            task = CheckTask(
                incident_id=incident_id, template_id=it["template_id"], kind="check", status="open",
                title=it["title"], domain=it["domain"], owner_role=it["owner_role"],
                evidence_required=it["evidence_required"], reason=it["why"],
                data_available=it["data_available"], hypothesis_id=hyps.get(it["domain"]),
                plan_version=version, source_system="zerotrace")
            session.add(task)
        if task.status == "open":
            task.rank, task.priority, task.rank_terms, task.plan_version = (
                it["rank"], it["priority"], it["terms"], version)
        keep.add(it["template_id"])
        out.append(task)
    for tid, t in existing.items():
        if tid not in keep and t.status == "open":
            t.status = "superseded"
    session.flush()
    if not reorder_only:
        _data_requests(session, incident_id, plan, version)
    return out


def _data_requests(session: Session, incident_id: str, plan: dict, version: int) -> None:
    by_src: dict[str, list[dict]] = {}
    for it in plan["items"]:
        if not it["data_available"] and it["data_source"]:
            by_src.setdefault(it["data_source"], []).append(it)
    have = {(t.title) for t in session.scalars(select(CheckTask).where(
        CheckTask.incident_id == incident_id, CheckTask.kind == "data_request"))}
    for src, its in sorted(by_src.items()):
        title = f"Data request: {src.replace('_', ' ')} records"
        if title in have:
            continue
        session.add(CheckTask(
            incident_id=incident_id, kind="data_request", status="open", title=title,
            owner_role=None, owner=its[0]["data_owner"], domain=None, plan_version=version,
            reason=("Needed for checks " + ", ".join(i["code"] for i in its)
                    + f". Ask {its[0]['data_owner']} for the {src.replace('_', ' ')} records of the affected runs."),
            data_available=False, source_system="zerotrace"))


def create_plan(session: Session, incident_id: str, actor: str, role: str,
                expected_version: int | None = None) -> dict:
    """Generate and store the plan. `expected_version` is the plan version the caller last saw;
    a different value raises Conflict (HTTP 409) with the current version."""
    rbac.assert_permitted(role, "incident.write")
    sync_library(session, actor)
    inc = session.get(Incident, incident_id)
    if expected_version is not None and expected_version != inc.plan_version:
        raise Conflict("the plan changed since you loaded it", {"current_version": inc.plan_version})
    plan = build_plan(session, incident_id)
    facts = incident_facts(session, incident_id)
    inc.plan_version += 1
    seed_competing_hypotheses(session, incident_id, facts)
    persist_plan(session, incident_id, plan, actor, inc.plan_version)
    audit.record(session, actor, "plan.create", f"incident:{incident_id}", None,
                 {"version": inc.plan_version, "checks": len(plan["items"]), "banner": plan["banner"]})
    plan["plan_version"] = inc.plan_version
    return plan


def refresh_after_evidence(session: Session, incident_id: str, actor: str, role: str,
                           expected_version: int | None = None) -> dict:
    """Re-rank the open checks so those that separate the leading hypotheses move up (FR-045)."""
    rbac.assert_permitted(role, "incident.write")
    inc = session.get(Incident, incident_id)
    if expected_version is not None and expected_version != inc.plan_version:
        raise Conflict("the plan changed since you loaded it", {"current_version": inc.plan_version})
    plan = build_plan(session, incident_id, discriminate=True)
    inc.plan_version += 1
    persist_plan(session, incident_id, plan, actor, inc.plan_version, reorder_only=True)
    audit.record(session, actor, "plan.reorder", f"incident:{incident_id}", None,
                 {"version": inc.plan_version, "leading": sorted(discriminating_domains(session, incident_id))})
    plan["plan_version"] = inc.plan_version
    return plan


def next_check(session: Session, incident_id: str) -> CheckTask | None:
    return session.scalars(select(CheckTask).where(
        CheckTask.incident_id == incident_id, CheckTask.kind == "check", CheckTask.status == "open")
        .order_by(CheckTask.rank)).first()
