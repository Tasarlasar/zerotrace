"""Facts about an incident read from stored records only. Shared by risk scoring, the check
engine and the remedy policy so all three describe the incident the same way.

Nothing here infers a cause. Scope statuses come from `incident_scope` (built by trace.scope).
"""
from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.correlation.incidents import incident_members
from zerotrace.models import (
    Batch,
    Complaint,
    ComplaintLabel,
    Incident,
    IncidentScope,
    Line,
    Product,
    ProductionRun,
    QualityTest,
    SupplierChange,
)
from zerotrace.nlp.rules import keyword_hits, load_rules
from zerotrace.nlp.taxonomy import NOVEL, Taxonomy, load_taxonomy
from zerotrace.trace import batch_candidates as bc
from zerotrace.trace.scope import build_scope

FIRM = ("confirmed", "potential")


def complaint_categories(session: Session, c: Complaint, rules: dict, min_conf: float = 0.55) -> set[str]:
    cats = set(keyword_hits(c.raw_text, rules))
    for lab in session.scalars(select(ComplaintLabel).where(ComplaintLabel.complaint_id == c.id)):
        if lab.label == NOVEL:
            continue
        # a person's label always counts; a model label counts only when it is confident
        if lab.source not in ("model", "rule") or (lab.confidence or 0) >= min_conf:
            cats.add(lab.label)
    return cats


def severity_of(c: Complaint, cats: set[str], tax: Taxonomy, risk_cfg: dict) -> str:
    """Highest severity class for one complaint. Safety flag wins; no category at all falls back
    to the configured `unclassified_severity`, so missing information never lowers severity."""
    if c.safety_flag:
        return "safety"
    scale = risk_cfg["severity_scale"]
    classes = [tax.categories[k]["severity_class"] for k in cats if k in tax.categories
               and tax.categories[k].get("severity_class") in scale]
    if not classes:
        return risk_cfg.get("unclassified_severity", "functional_major")
    return max(classes, key=lambda k: scale[k])


def scope_rows(session: Session, incident_id: str) -> list[IncidentScope]:
    rows = list(session.scalars(select(IncidentScope).where(IncidentScope.incident_id == incident_id)))
    if not rows:
        build_scope(session, incident_id)
        rows = list(session.scalars(select(IncidentScope).where(IncidentScope.incident_id == incident_id)))
    return rows


def incident_facts(session: Session, incident_id: str, tax: Taxonomy | None = None,
                   rules: dict | None = None) -> dict:
    tax, rules = tax or load_taxonomy(), rules or load_rules()
    inc = session.get(Incident, incident_id)
    members = incident_members(session, incident_id)
    complaints = [session.get(Complaint, m.complaint_id) for m in members]
    cat_count: Counter = Counter()
    terms: set[str] = set()
    for c in complaints:
        cats = complaint_categories(session, c, rules)
        cat_count.update(cats)
        for words in keyword_hits(c.raw_text, rules).values():
            terms.update(w.strip() for w in words)
    rows = scope_rows(session, incident_id)
    in_scope = {r.entity_type for r in rows if r.impact_status in FIRM}
    runs = [r for r in rows if r.entity_type == "production_run"]
    run_ids = [r.entity_id for r in runs]
    run_objs = [session.get(ProductionRun, rid) for rid in run_ids]
    lines = sorted({session.get(ProductionRun, rid).line_id for rid in run_ids})
    line_codes = sorted(session.get(Line, lid).code for lid in lines)
    equipment = sorted({r.equipment for r in run_objs if r and r.equipment})
    shifts = sorted({r.shift for r in run_objs if r and r.shift})
    lead_lots = [r for r in rows if r.entity_type == "material_lot" and (r.basis or {}).get("lead_suspect")]
    suppliers = [r for r in rows if r.entity_type == "supplier"]
    batch_rows = [r for r in rows if r.entity_type == "batch" and r.impact_status in FIRM]
    products: set[str] = set()
    families: set[str] = set()
    serial_products = False
    for r in batch_rows:
        b = session.get(Batch, r.entity_id)
        p = session.get(Product, b.product_id)
        products.add(p.code)
        if p.family:
            families.add(p.family)
        serial_products = serial_products or bool(p.carries_serials)
    for c in complaints:                      # products of complaints without a firm batch
        if c.product_id and not bc.firm_batch_ids(session, c.id):
            p = session.get(Product, c.product_id)
            products.add(p.code)
            if p.family:
                families.add(p.family)
    sup_ids = [(r.basis or {}).get("supplier_code") for r in suppliers]
    sup_db_ids = [r.entity_id for r in suppliers]
    test_runs = [session.scalars(select(QualityTest.id).where(
        QualityTest.production_run_id == rid, QualityTest.kind == "process_parameter")).first()
        for rid in run_ids]
    batch_ids = [r.entity_id for r in batch_rows]
    tests_ok = bool(batch_ids) and session.scalars(select(QualityTest.id).where(
        QualityTest.batch_id.in_(batch_ids), QualityTest.kind == "test")).first() is not None
    notice = bool(sup_db_ids) and session.scalars(select(SupplierChange.id).where(
        SupplierChange.supplier_id.in_(sup_db_ids))).first() is not None
    n = max(len(complaints), 1)
    return {
        "incident_id": incident_id,
        "status": inc.status,
        "novel": bool(inc.novelty_flag),
        "n_complaints": len(complaints),
        "categories": sorted(cat_count),
        "category_share": {k: v / n for k, v in cat_count.items()},
        "terms": sorted(terms),
        "products": sorted(products),
        "families": sorted(families),
        "multi_product": len(products) > 1,
        "runs": sorted((r.basis or {}).get("run_ref", "") for r in runs),
        "single_run": len(runs) == 1,
        "lines": line_codes,
        "single_line": len(line_codes) == 1,
        "equipment": equipment,
        "shifts": shifts,
        "shared_lot": bool(lead_lots),
        "shared_lots": sorted((r.basis or {}).get("lot_code", "") for r in lead_lots),
        "shared_supplier": bool(suppliers),
        "suppliers": sorted(filter(None, sup_ids)),
        "has_serials": serial_products,
        "scope_types": sorted(in_scope | ({"line"} if line_codes else set())
                              | ({"equipment"} if equipment else set())),
        "data_process_log": any(test_runs),
        "data_test_results": tests_ok,
        "data_change_notice": notice,
        "batches": sorted((r.basis or {}).get("batch_code", "") for r in batch_rows),
        "symptoms": ", ".join(sorted(cat_count)) or "unclassified",
        "safety_flag": any(c.safety_flag for c in complaints),
    }
