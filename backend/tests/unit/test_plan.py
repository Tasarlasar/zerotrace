"""Check library and plan failure handling (TRD 8.2, 8.3, 8.7; FR-040, FR-041)."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.investigation import check_library as lib
from zerotrace.investigation import plan as P
from zerotrace.models import AuditEvent, CheckTemplate, Incident


@pytest.fixture()
def s(engine):
    with Session(engine) as session:
        lib.sync_library(session)
        inc = Incident(title="empty incident")
        session.add(inc)
        session.flush()
        session.info["inc"] = inc.id
        yield session


def test_seed_library_has_about_sixty_checks_in_every_domain_with_required_fields(s):
    ts = lib.active_templates(s)
    assert 55 <= len(ts) <= 70
    data = lib.load_library_file()
    assert {t.domain for t in ts} == set(data["domain_order"])             # all nine domains
    for t in ts:
        assert t.owner_role and t.evidence_required and t.expected_result and t.why and 0 <= t.effort <= 1
    assert lib.sync_library(s) == 0                                        # idempotent, never overwrites


def test_plan_without_facts_is_deterministic_and_sorted_by_priority_then_domain(s):
    a, b = P.build_plan(s, s.info["inc"]), P.build_plan(s, s.info["inc"])
    assert [(i["code"], i["priority"]) for i in a["items"]] == [(i["code"], i["priority"]) for i in b["items"]]
    prios = [i["priority"] for i in a["items"]]
    assert prios == sorted(prios, reverse=True)
    assert all(i["why"] for i in a["items"])


def test_priority_formula_weights():
    assert sum(P.W.values()) == pytest.approx(1.0)
    assert P.W == {"symptom": 0.4, "scope": 0.25, "yield": 0.2, "effort": 0.15}
    assert P.symptom_relevance({"contamination": 1.0, "*": 0.2}, ["sensory"]) == 0.2
    assert P.symptom_relevance({"contamination": 1.0, "*": 0.2}, []) == 0.2
    assert P.symptom_relevance({"contamination": 1.0, "*": 0.2}, ["sensory", "contamination"]) == 1.0


def test_no_applicable_template_gives_cross_cutting_only_with_banner(s):
    for t in lib.active_templates(s):
        t.applicability = {"when": {"fact": "has_serials"}, "why_if": []}   # false for this incident
    plan = P.build_plan(s, s.info["inc"])
    assert plan["banner"] == "No library match; add checks manually"
    assert plan["items"] and {i["domain"] for i in plan["items"]} == {"cross_cutting"}


def test_rule_error_skips_that_template_and_records_the_error(s):
    t = s.scalars(select(CheckTemplate).where(CheckTemplate.code == "SUP-02")).one()
    t.applicability = {"when": {"fact": "no_such_fact"}, "why_if": []}
    plan = P.build_plan(s, s.info["inc"])
    assert "SUP-02" not in [i["code"] for i in plan["items"]]
    assert plan["skipped"] == [{"code": "SUP-02", "error": "unknown fact 'no_such_fact'"}]
    assert t.rule_error == "unknown fact 'no_such_fact'" and plan["banner"] is None


def test_unavailable_data_source_keeps_the_check_and_creates_one_request_per_source(s):
    plan = P.create_plan(s, s.info["inc"], "qi.rao", "QI")
    mat01 = next(i for i in plan["items"] if i["code"] == "MAT-01")
    assert mat01["data_available"] is False and mat01["data_owner"] == "stores / supplier quality"
    from zerotrace.models import CheckTask
    reqs = s.scalars(select(CheckTask).where(CheckTask.kind == "data_request")).all()
    titles = [r.title for r in reqs]
    assert len(titles) == len(set(titles)) and "Data request: lot certs records" in titles
    assert next(r for r in reqs if "lot certs" in r.title).owner == "stores / supplier quality"


def test_qm_adds_edits_and_retires_checks_with_audit_and_roles(s):
    spec = {"code": "CHK-QM-1", "domain": "materials", "title": "Check pallet labels", "owner_role": "PS",
            "evidence_required": "photo", "expected_result": "labels match", "effort": 0.9,
            "symptoms": {"packaging": 1.0, "*": 0.2}, "scope_entities": ["batch"]}
    with pytest.raises(PermissionDenied):
        lib.add_template(s, "qi.rao", "QI", spec)
    with pytest.raises(ValidationFailed):
        lib.add_template(s, "qm.iyer", "QM", {**spec, "title": ""})
    lib.add_template(s, "qm.iyer", "QM", spec)
    with pytest.raises(ValidationFailed):
        lib.add_template(s, "qm.iyer", "QM", spec)                         # duplicate code
    assert "CHK-QM-1" in [i["code"] for i in P.build_plan(s, s.info["inc"])["items"]]   # next plan has it
    t = lib.edit_template(s, "CHK-QM-1", "qm.iyer", "QM", "tighten", effort=0.5)
    assert t.version == 2 and t.effort == 0.5
    with pytest.raises(ValidationFailed):
        lib.edit_template(s, "CHK-QM-1", "qm.iyer", "QM", "bad field", status="approved")
    with pytest.raises(ValidationFailed):
        lib.edit_template(s, "CHK-QM-1", "qm.iyer", "QM", "", effort=0.4)
    lib.retire_template(s, "CHK-QM-1", "qm.iyer", "QM", "obsolete")
    assert "CHK-QM-1" not in [i["code"] for i in P.build_plan(s, s.info["inc"])["items"]]
    acts = [a.action for a in s.scalars(select(AuditEvent))]
    assert {"library.add", "library.edit", "library.retire"} <= set(acts)


def test_effective_yield_blends_prior_with_experience(s):
    t = s.scalars(select(CheckTemplate).where(CheckTemplate.code == "MAT-01")).one()
    assert lib.effective_yield(t) == pytest.approx(t.yield_prior)
    t.uses, t.found = 20, 20
    assert lib.effective_yield(t) == pytest.approx((20 + t.yield_prior * 5) / 25)


def test_fill_handles_lists_and_missing_values():
    assert lib.fill("lots {shared_lots}", {"shared_lots": ["L-1", "L-2"]}) == "lots L-1, L-2"
    assert lib.fill("lots {shared_lots}", {"shared_lots": []}) == "lots none recorded"
    assert lib.fill("x {nothing}", {}) == "x none recorded"
