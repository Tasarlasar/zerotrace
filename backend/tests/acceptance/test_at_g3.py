"""G3 acceptance tests: AT-S1-07..12 and AT-S2-02 (log widening), 03, 04 (TRD 14.2, 14.3).

The tests in this module share one replayed database and run in file order: the check plan, then the
investigation and verification, then customer resolution, risk, and closure with library learning,
then scenario 2, then safety escalation. Nothing here is sent: the mailbox is a temp directory.
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from zerotrace import config
from zerotrace.errors import (
    ApprovalRequired,
    Conflict,
    InvalidTransition,
    PermissionDenied,
    ValidationFailed,
)
from zerotrace.investigation import capa as capa_mod
from zerotrace.investigation import containment as cont
from zerotrace.investigation import hypotheses as hyp
from zerotrace.investigation import learning, similar
from zerotrace.investigation import plan as P
from zerotrace.investigation import state as sm
from zerotrace.investigation import tasks as tk
from zerotrace.investigation.log_evidence import attach_log_window
from zerotrace.models import (
    Alert,
    ApprovalTask,
    AuditEvent,
    CheckTask,
    CheckTemplate,
    Complaint,
    Customer,
    Draft,
    Hypothesis,
    Incident,
    IncidentScope,
    Resolution,
)
from zerotrace.nlp.pipeline import ingest_and_process
from zerotrace.resolution import drafts, remedies, sla
from zerotrace.resolution import policy as pol
from zerotrace.risk import scoring

CAUSE_WORDS = ("caused by", "root cause", "the cause is", "contaminated", "supplier", "S-07", "L-7701")


@pytest.fixture(scope="module")
def inc1(replayed):
    return replayed.incident_of("C-S1-2")


@pytest.fixture(scope="module")
def inc2(replayed):
    return replayed.incident_of("C-S2-1")


@pytest.fixture(scope="module")
def policy(replayed):
    return pol.load_policy(replayed.s)


def hyps(s, inc):
    return {h.domain: h for h in s.scalars(select(Hypothesis).where(Hypothesis.incident_id == inc))}


# ---------------------------------------------------------------------- AT-S1-07
def test_at_s1_07_check_plan_orders_upstream_checks_first_with_reasons(replayed, inc1):
    s = replayed.s
    plan = P.create_plan(s, inc1, "qi.rao", "QI")
    items = plan["items"]
    assert plan["novel"] is True and plan["banner"] is None and plan["skipped"] == []
    assert len(items) >= 40 and [i["rank"] for i in items] == list(range(1, len(items) + 1))
    first5 = items[:5]
    assert first5[0]["broad_sweep"] and first5[1]["broad_sweep"]          # novel: broad sweep first
    assert {"supplier_change_control", "materials"} <= {i["domain"] for i in first5}
    for it in first5:
        if it["domain"] in ("supplier_change_control", "materials") or it["code"] == "XCT-01":
            assert "L-7701" in it["why"]                                   # cites the shared upstream entity
    assert any("S-07" in it["why"] for it in first5)
    domains = {i["domain"] for i in items}
    assert {"equipment", "packaging", "process_parameters"} <= domains     # competing explanations stay in
    h = hyps(s, inc1)
    assert {"materials", "supplier_change_control", "equipment", "packaging"} <= set(h)
    assert len({x.id for x in h.values()}) == len(h)                       # separate objects
    assert all(x.state == "proposed" and x.created_by == "system" for x in h.values())
    # deterministic: the same inputs give the same plan
    again = P.build_plan(s, inc1)
    assert [(i["code"], i["priority"]) for i in again["items"]] == [(i["code"], i["priority"]) for i in items]
    # stored as tasks, with a data request naming an owner for each unavailable source
    stored = s.scalars(select(CheckTask).where(CheckTask.incident_id == inc1, CheckTask.kind == "check")).all()
    assert len(stored) == len(items) and all(t.reason for t in stored)
    reqs = s.scalars(select(CheckTask).where(CheckTask.incident_id == inc1, CheckTask.kind == "data_request")).all()
    assert reqs and all(r.owner and "Needed for checks" in r.reason for r in reqs)
    assert any("lot certs" in r.title for r in reqs)
    # optimistic concurrency: a stale plan version is refused with the current one
    with pytest.raises(Conflict) as exc:
        P.create_plan(s, inc1, "qi.rao", "QI", expected_version=0)
    assert exc.value.details["current_version"] == 1 and exc.value.status == 409


def test_fr_044_assignment_completion_and_notifications(replayed, inc1):
    s = replayed.s
    t = s.scalars(select(CheckTask).where(CheckTask.incident_id == inc1, CheckTask.kind == "check")
                  .order_by(CheckTask.rank)).first()
    now = datetime(2025, 7, 1, 9, 0)
    with pytest.raises(PermissionDenied):
        tk.assign_task(s, t.id, "ps.kumar", now + timedelta(hours=10), "csa.mehta", "CSA")
    tk.assign_task(s, t.id, "ps.kumar", now + timedelta(hours=10), "qi.rao", "QI")
    with pytest.raises(ValidationFailed):                                  # needs a result or a reason
        tk.complete_task(s, t.id, "ps.kumar", "PS")
    with pytest.raises(PermissionDenied):                                  # PS only for own tasks
        tk.complete_task(s, t.id, "ps.other", "PS", result="x")
    assert tk.notify_due(s, now) == [f"task_due:{t.id}"]
    assert tk.notify_due(s, now) == [f"task_due:{t.id}"]
    assert s.query(Alert).filter_by(kind="task_due_soon").count() == 1     # idempotent
    assert tk.notify_due(s, now + timedelta(hours=11)) == [f"task_overdue:{t.id}"]
    done = tk.complete_task(s, t.id, "ps.kumar", "PS", not_available_reason="log system offline")
    assert done.outcome == "not_available" and done.status == "done" and done.result is None


# ---------------------------------------------------------------------- AT-S1-09
def test_at_s1_09_containment_awaits_qm_and_no_external_write_exists(replayed, inc1):
    s = replayed.s
    t = cont.recommend_containment(s, inc1)
    assert t.status == "pending" and t.assigned_role == "QM" and t.kind == "containment"
    assert {b["batch_code"] for b in t.payload["batches"]} == {"B401", "B402", "B205", "B206"}
    assert [x["lot_code"] for x in t.payload["lots"]] == ["L-7701"]
    assert {b["batch_code"] for b in t.payload["not_included_unverified_batches"]} == {"B380"}
    assert t.payload["external_write"] is False
    assert cont.recommend_containment(s, inc1).id == t.id                  # idempotent
    for role in ("QI", "CSA", "PS", "EXEC", "DA", "SYSTEM"):
        with pytest.raises(PermissionDenied):
            cont.decide_containment(s, t.id, True, "someone", role, "ok")
    assert s.get(ApprovalTask, t.id).status == "pending"
    # no code path can write outside ZeroTrace: only the mailbox file writer and the local LLM client
    src = Path(config.ROOT / "backend" / "src" / "zerotrace")
    pat = re.compile(r"^\s*(import|from)\s+(requests|httpx|smtplib|ftplib|socket|paramiko|urllib)", re.M)
    users = sorted(str(p.relative_to(src)) for p in src.rglob("*.py") if pat.search(p.read_text()))
    assert users == ["resolution/llm_gateway.py"] or users == [], users
    assert not any("OutboundClient" in p.read_text() for p in src.rglob("*.py"))


# ---------------------------------------------------------------------- AT-S1-08
def test_at_s1_08a_verified_is_impossible_without_evidence_and_for_non_qm(replayed, inc1):
    s = replayed.s
    sup = hyps(s, inc1)["supplier_change_control"]
    for who in (("qi.rao", "QI"), ("system", "SYSTEM"), ("ps.kumar", "PS"), ("csa.mehta", "CSA")):
        with pytest.raises(PermissionDenied):
            hyp.verify_hypothesis(s, sup.id, who[0], who[1], "because")
    with pytest.raises(PermissionDenied):
        hyp.set_state(s, sup.id, "verified", "qi.rao", "QI", "force")
    with pytest.raises(ValidationFailed):                                  # QM, but nothing proposed or evidenced
        hyp.verify_hypothesis(s, sup.id, "qm.iyer", "QM", "because")
    with pytest.raises(IntegrityError), s.begin_nested():                  # the database refuses it too
        s.execute(text("UPDATE hypothesis SET state='verified' WHERE id=:i"), {"i": sup.id})
    s.refresh(sup)
    assert sup.state == "proposed" and sup.verified_by is None


def test_at_s1_08b_evidence_needs_a_real_source_reference(replayed, inc1):
    s = replayed.s
    for ref in ("", "   "):
        with pytest.raises(ValidationFailed):
            hyp.add_evidence(s, inc1, ref, "d", "high", "lab_report", "qi.rao", "QI")
    with pytest.raises(ValidationFailed):                                  # reference to a record that does not exist
        hyp.add_evidence(s, inc1, "supplier_change:SCN-DOES-NOT-EXIST", "d", "high",
                         "supplier_change_notice", "qi.rao", "QI")
    with pytest.raises(ValidationFailed):
        hyp.add_evidence(s, inc1, "lab_report:LR-1", "d", "extreme", "lab_report", "qi.rao", "QI")
    with pytest.raises(PermissionDenied):                                  # EXEC cannot enter evidence
        hyp.add_evidence(s, inc1, "lab_report:LR-1", "d", "high", "lab_report", "exec.x", "EXEC")


def test_at_s1_08c_supplier_hypothesis_becomes_verified_only_through_the_gate(replayed, inc1):
    s = replayed.s
    h = hyps(s, inc1)
    sup = h["supplier_change_control"]
    # people move the incident into investigation; the system cannot
    with pytest.raises(PermissionDenied):
        sm.transition(s, inc1, "triage", "system", "SYSTEM", "auto")
    sm.transition(s, inc1, "triage", "qi.rao", "QI", "analyst opened the incident")
    with pytest.raises(PermissionDenied):
        sm.transition(s, inc1, "investigating", "qi.rao", "QI", "QI cannot confirm")
    with pytest.raises(ValidationFailed):
        sm.transition(s, inc1, "investigating", "qm.iyer", "QM", "  ")
    sm.transition(s, inc1, "investigating", "qm.iyer", "QM", "five related complaints share lot L-7701")
    with pytest.raises(InvalidTransition):                                 # no skipping straight to verified
        sm.transition(s, inc1, "cause_verified", "qm.iyer", "QM", "skip")
    with pytest.raises(InvalidTransition):                                 # containment needs an approved decision
        sm.transition(s, inc1, "containment", "qm.iyer", "QM", "skip")
    # the engine reorders checks once evidence arrives (FR-045)
    before = {t.template_id: t.rank for t in s.scalars(select(CheckTask).where(
        CheckTask.incident_id == inc1, CheckTask.kind == "check", CheckTask.status.in_(("open", "assigned"))))}
    notice = hyp.add_evidence(s, inc1, "supplier_change:SCN-S07-0031",
                              "Supplier changed the manufacturing route of PA-7 on 2025-04-21; incoming "
                              "inspection specification unchanged", "medium", "supplier_change_notice",
                              "qi.rao", "QI")
    assert notice.ref_resolved is True
    n_link = hyp.link_evidence(s, sup.id, notice.id, "supports", "qi.rao", "QI")
    assert s.get(Hypothesis, sup.id).state == "investigating" and n_link.weight == "medium"
    sc = hyp.evidence_score(s, sup.id)
    assert sc["supporting"] == 2 and sc["contradicting"] == 0 and sc["score"] == pytest.approx(2 + sc["prior"])
    plan = P.refresh_after_evidence(s, inc1, "qi.rao", "QI")
    assert plan["plan_version"] == 2
    sup_tasks = s.scalars(select(CheckTask).where(
        CheckTask.incident_id == inc1, CheckTask.domain == "supplier_change_control",
        CheckTask.status.in_(("open", "assigned")))).all()
    assert sup_tasks and all(t.rank_terms["discriminating"] == P.DISCRIMINATING_BONUS for t in sup_tasks)
    assert min(t.rank for t in sup_tasks) <= min(before[t.template_id] for t in sup_tasks)
    # QI proposes the supplier hypothesis as the cause: still not verified
    containment_task = s.scalars(select(ApprovalTask).where(
        ApprovalTask.incident_id == inc1, ApprovalTask.kind == "containment")).one()
    cont.decide_containment(s, containment_task.id, True, "qm.iyer", "QM", "hold the four batches and lot")
    assert s.get(Incident, inc1).status == "containment"
    hyp.propose_cause(s, sup.id, "qi.rao", "QI", "notice and shared lot point to supplier")
    assert s.get(Incident, inc1).status == "cause_proposed" and s.get(Hypothesis, sup.id).state != "verified"
    with pytest.raises(ValidationFailed):                                  # only a medium notice: not enough
        hyp.verify_hypothesis(s, sup.id, "qm.iyer", "QM", "notice alone")
    # complaints are not independent evidence, however they are weighted
    c_ev = hyp.add_evidence(s, inc1, "complaint:C-S1-1", "customer says particles", "high", "complaint",
                            "qi.rao", "QI")
    hyp.link_evidence(s, sup.id, c_ev.id, "supports", "qi.rao", "QI")
    with pytest.raises(ValidationFailed):
        hyp.verify_hypothesis(s, sup.id, "qm.iyer", "QM", "complaints only")
    lab = hyp.add_evidence(s, inc1, "lab_report:LR-2025-0457", "Residue in retained sample of lot L-7701 "
                           "matches PA-7 by-product", "high", "lab_report", "qi.rao", "QI",
                           observed_value="0.8 g/kg")
    assert lab.ref_resolved is False                                       # a document reference, stored as stated
    hyp.link_evidence(s, sup.id, lab.id, "supports", "qi.rao", "QI")
    # an unresolved high-weight contradiction blocks verification until someone addresses it
    con = hyp.add_evidence(s, inc1, "lab_report:LR-2025-0458", "Second retained sample clean", "high",
                           "lab_report", "qi.rao", "QI")
    clink = hyp.link_evidence(s, sup.id, con.id, "contradicts", "qi.rao", "QI")
    with pytest.raises(ValidationFailed) as exc:
        hyp.verify_hypothesis(s, sup.id, "qm.iyer", "QM", "lab found residue")
    assert "contradiction" in exc.value.message
    ranked = hyp.rank_hypotheses(s, inc1)                                  # contradiction shown with equal prominence
    assert next(r for r in ranked if r["hypothesis_id"] == sup.id)["contradicting"] == 3
    hyp.resolve_contradiction(s, clink.id, "qi.rao", "QI", "sample LR-0458 was taken from a different lot")
    with pytest.raises(ValidationFailed):
        hyp.verify_hypothesis(s, sup.id, "qm.iyer", "QM", "")             # rationale required
    out = hyp.verify_hypothesis(s, sup.id, "qm.iyer", "QM", "Change notice SCN-S07-0031 and lab report "
                                "LR-2025-0457 link the residue to lot L-7701 from supplier S-07")
    assert out.state == "verified" and out.verified_by == "qm.iyer" and out.verified_at
    assert s.get(Incident, inc1).status == "cause_verified"
    assert s.get(type(lab), lab.id).reviewed_by == "qm.iyer"
    others = [x for d, x in hyps(s, inc1).items() if d != "supplier_change_control"]
    assert others and all(x.state != "verified" for x in others)           # competing hypotheses stay separate


def test_audit_chain_still_verifies_after_the_investigation(replayed):
    from zerotrace import audit
    ok, bad = audit.verify_chain(replayed.s)
    assert ok and bad is None
    actions = {a.action for a in replayed.s.scalars(select(AuditEvent))}
    assert {"hypothesis.verify", "incident.transition", "containment.decide", "evidence.add", "plan.create",
            "remedy.propose", "draft.create"} <= actions


# ---------------------------------------------------------------------- AT-S1-10
def test_at_s1_10_tier1_proposals_for_a_to_e_blocked_until_approved(replayed, inc1, policy, tmp_path):
    s = replayed.s
    # the pipeline already recommended a remedy for every member as it joined (C-S1-1 by catch-up)
    assert s.query(Resolution).filter(Resolution.incident_id == inc1).count() == 5
    out = remedies.propose_for_incident(s, inc1, policy)
    assert out["proactive"] == []                                          # everyone in scope already complained
    res = list(s.scalars(select(Resolution).where(Resolution.incident_id == inc1, Resolution.origin == "complaint")))
    by_ref = {}
    for r in res:
        by_ref[s.get(Customer, r.customer_id).source_ref] = r
    assert set(by_ref) == {f"CUST-S1-{x}" for x in "ABCDE"}
    for ref, r in by_ref.items():
        assert r.remedy_tier == "1" and r.status == "proposed" and r.policy_version == policy.version
        assert r.rule_id == ("R-011" if ref.endswith("D") else "R-010")
        assert r.inputs["rule_text"] and r.inputs["value"] <= 100 and r.approved_by is None
        assert "awaiting approval" in remedies.blocked_reason(s, r)       # recommended but blocked
    # drafts exist, wording does not assert a cause, nothing is sent
    for r in res:
        ds = s.scalars(select(Draft).where(Draft.resolution_id == r.id)).all()
        kinds = {d.kind for d in ds}
        assert {"acknowledgement", "remedy_offer", "interim_update"} <= kinds
        for d in ds:
            assert d.status == "draft" and d.sent_at is None and d.approved_by is None
            assert not any(w.lower() in d.body.lower() for w in CAUSE_WORDS), d.body
        upd = next(d for d in ds if d.kind == "interim_update")
        assert "do not yet know the cause" in upd.body and re.search(r"by \d{2} \w+ \d{4}", upd.body)
        offer = next(d for d in ds if d.kind == "remedy_offer")
        assert "do not need to send proof" in offer.body
    assert s.scalars(select(Draft).where(Draft.status == "sent")).first() is None
    assert remedies.propose_for_incident(s, inc1, policy)["complaint_resolutions"][0].id in {r.id for r in res}
    assert len(s.scalars(select(Resolution).where(Resolution.incident_id == inc1)).all()) == 5   # idempotent
    # nothing moves without approval
    r_a = by_ref["CUST-S1-A"]
    with pytest.raises(ApprovalRequired):
        remedies.advance(s, r_a.id, "offered", "csa.mehta", "CSA", "phoned")
    offer_a = s.scalars(select(Draft).where(Draft.resolution_id == r_a.id, Draft.kind == "remedy_offer")).one()
    with pytest.raises(ApprovalRequired):                                  # unapproved draft cannot be sent
        drafts.send_approved(s, offer_a.id, "csa.mehta", "CSA", directory=tmp_path)
    drafts.approve_draft(s, offer_a.id, "csa.mehta", "CSA")
    with pytest.raises(ApprovalRequired):                                  # approved draft, but the remedy is not
        drafts.send_approved(s, offer_a.id, "csa.mehta", "CSA", directory=tmp_path)
    assert list(tmp_path.glob("*.eml")) == []
    # the CSA is the approver for tier 1; the system that proposed it is not
    with pytest.raises(PermissionDenied):
        remedies.approve_resolution(s, r_a.id, "exec.x", "EXEC", "ok")
    remedies.approve_resolution(s, r_a.id, "csa.mehta", "CSA", "customer A reported residue; replacement")
    assert r_a.status == "approved" and r_a.approved_by == "csa.mehta"
    sent = drafts.send_approved(s, offer_a.id, "csa.mehta", "CSA", directory=tmp_path)
    eml = (tmp_path / f"{sent.id}.eml").read_text()
    assert sent.status == "sent" and "X-ZeroTrace-Approved-By: csa.mehta" in eml
    # SLA clock (4 business hours) is visible and moves from ok to warning to breached
    c1 = s.get(Complaint, by_ref["CUST-S1-A"].complaint_id)
    t0 = c1.received_at
    ok = sla.sla_clock(s, c1.id, policy, now=t0)
    assert ok["state"] == "ok" and ok["target_business_hours"] == 4 and ok["due_at"] > t0
    warn = sla.sla_clock(s, c1.id, policy, now=sla.add_business_hours(t0, 3.1, policy.data))
    breach = sla.sla_clock(s, c1.id, policy, now=sla.add_business_hours(t0, 4.5, policy.data))
    assert warn["state"] == "warning" and breach["state"] == "breached"
    sla.acknowledge(s, c1.id, "csa.mehta", "CSA", at=t0 + timedelta(hours=1))
    assert sla.sla_clock(s, c1.id, policy, now=t0 + timedelta(days=3))["state"] == "acknowledged"


# ---------------------------------------------------------------------- AT-S1-12
def test_at_s1_12_risk_band_with_uncertainty_shown_separately(replayed, inc1):
    s = replayed.s
    out = scoring.store_incident_score(s, inc1)
    inc = s.get(Incident, inc1)
    assert inc.risk_band in ("High", "Critical") and inc.risk_score >= 50
    d = inc.risk_detail
    assert d["uncertainty"]["value"] == inc.uncertainty and d["risk"]["value"] == inc.risk_score
    assert inc.risk_config_version == 1 and d["config_version"] == 1
    gaps = d["uncertainty"]["gaps"]
    assert any(g["kind"] == "batch_unconfirmed" and g["complaint"] == "C-S1-4" for g in gaps)
    assert d["uncertainty"]["terms"]["missing_batch_share"] == pytest.approx(0.2)
    assert d["sort_key"] == pytest.approx(inc.risk_score + 10 * inc.uncertainty, abs=0.01)
    # uncertainty never reduced the score: recomputing the formula without it gives the same Risk
    f = out["risk"].factors
    assert scoring.compute_risk(f, scoring.load_risk_cfg(s)).risk == inc.risk_score
    assert "T = 0" in d["trend_note"]                                      # no baseline: stated, not hidden


# ---------------------------------------------------------------------- AT-S1-11 and closure
def _walk_resolution_to_closed(s, r):
    if r.status == "proposed":                  # customer A's remedy was approved in AT-S1-10
        remedies.approve_resolution(s, r.id, "csa.mehta", "CSA", "approved")
    remedies.advance(s, r.id, "offered", "csa.mehta", "CSA", "offered by phone")
    remedies.advance(s, r.id, "accepted", "csa.mehta", "CSA", "customer chose replacement")
    remedies.advance(s, r.id, "fulfilled", "csa.mehta", "CSA", "dispatched")
    remedies.advance(s, r.id, "closed", "csa.mehta", "CSA", "done")


def test_at_s1_11_closure_queues_a_new_check_and_retrieval_finds_the_incident(replayed, inc1, policy):
    s = replayed.s
    qm, qi = ("qm.iyer", "QM"), ("qi.rao", "QI")
    # a completed check that found the cause feeds the yield proposal
    sup_task = s.scalars(select(CheckTask).where(CheckTask.incident_id == inc1, CheckTask.kind == "check",
                                                 CheckTask.domain == "supplier_change_control",
                                                 CheckTask.status.in_(("open", "assigned")))
                         .order_by(CheckTask.rank)).first()
    tk.complete_task(s, sup_task.id, "qi.rao", "QI", result="Notice SCN-S07-0031 found", outcome="finding")
    # closure drafts for every customer in scope (R-060) exist and may state the verified cause
    closing = remedies.draft_closure_updates(s, inc1, policy)
    assert len(closing) == 5 and all(d.status == "draft" for d in closing)
    assert all("What we found:" in d.body for d in closing)
    # CAPA: required fields, effectiveness, and the human sign-off
    spec = {"description": "Add residue test to incoming inspection of processing aid PA-7 lots",
            "owner": "qi.rao", "due": datetime.now() + timedelta(days=14),
            "rationale": "Incoming inspection did not cover the changed attribute",
            "scope": "All lots of PA-7 from supplier S-07", "verification_method": "Review first 3 lots' residue results",
            "effectiveness_review_date": datetime.now() + timedelta(days=30)}
    with pytest.raises(ValidationFailed):
        capa_mod.create_capa(s, inc1, {**spec, "owner": ""}, *qi)
    c = capa_mod.create_capa(s, inc1, spec, *qi)
    with pytest.raises(PermissionDenied):
        capa_mod.approve_capa(s, c.id, "csa.mehta", "CSA", "ok")
    capa_mod.approve_capa(s, c.id, *qm, "approved")
    assert s.get(Incident, inc1).status == "actions_in_progress"
    capa_mod.verify_actions(s, c.id, *qm, "residue test in the inspection plan, first lot passed")
    assert s.get(Incident, inc1).status == "monitoring"
    nums = capa_mod.effectiveness_numbers(s, c.id, as_of=datetime.now() + timedelta(days=60))
    assert nums["before"]["rate_per_1000_units"] is None or nums["after"]["rate_per_1000_units"] is None
    assert nums["note"] and "not normalisable" in nums["note"]             # missing volume is not shown as zero
    # closing is refused while effectiveness is unsigned and resolutions are open
    with pytest.raises(InvalidTransition):
        sm.transition(s, inc1, "closed", *qm, "try")
    capa_mod.sign_off_effectiveness(s, c.id, "effective", *qm, nums)
    with pytest.raises(PermissionDenied):
        capa_mod.sign_off_effectiveness(s, c.id, "effective", "csa.mehta", "CSA", nums)
    with pytest.raises(InvalidTransition) as exc:
        sm.transition(s, inc1, "closed", *qm, "try again")
    assert "resolution" in exc.value.message
    res = list(s.scalars(select(Resolution).where(Resolution.incident_id == inc1)))
    for r in res[:4]:
        _walk_resolution_to_closed(s, r)
    with pytest.raises(PermissionDenied):
        remedies.waive(s, res[4].id, "csa.mehta", "CSA", "customer unreachable")
    remedies.waive(s, res[4].id, *qm, "customer unreachable after three attempts")
    assert res[4].status == "waived" and res[4].waived_by == "qm.iyer"
    sm.transition(s, inc1, "closed", *qm, "effectiveness confirmed and customer resolutions closed")
    assert s.get(Incident, inc1).status == "closed"
    # the closure review queued proposals; nothing changed in the library yet
    pend = s.scalars(select(ApprovalTask).where(ApprovalTask.incident_id == inc1,
                                                ApprovalTask.kind.like("library_%"))).all()
    kinds = {t.kind: t for t in pend}
    assert {"library_new_check", "library_yield"} <= set(kinds) and all(t.status == "pending" for t in pend)
    new = kinds["library_new_check"]
    assert "residue test on incoming lots after supplier change notice" in new.payload["title"].lower()
    tpl = s.scalars(select(CheckTemplate).where(CheckTemplate.code == new.payload["template_code"])).one()
    assert tpl.status == "proposed" and tpl.source == f"from incident {inc1}"
    assert tpl.code not in [i["code"] for i in P.build_plan(s, inc1)["items"]]     # not in plans before approval
    sup_tpl = s.get(CheckTemplate, sup_task.template_id)
    assert (sup_tpl.uses, sup_tpl.found) == (0, 0)                         # yield unchanged until approved
    for role in (("csa.mehta", "CSA"), ("qi.rao", "QI")):
        with pytest.raises(PermissionDenied):
            learning.decide_proposal(s, new.id, True, *role, "ok")
    learning.decide_proposal(s, new.id, True, *qm, "good gap in incoming inspection")
    learning.decide_proposal(s, kinds["library_yield"].id, True, *qm, "record the finding")
    assert s.get(CheckTemplate, tpl.id).status == "approved"
    assert (sup_tpl.uses, sup_tpl.found) == (1, 1)
    with pytest.raises(ValidationFailed):                                  # a decision is final
        learning.decide_proposal(s, new.id, True, *qm, "again")
    assert tpl.code in [i["code"] for i in P.build_plan(s, inc1)["items"]]
    # a differently worded later complaint retrieves the closed incident in the top 3
    top = similar.similar_incidents(s, "grit in the drink mix", replayed.m, k=3)
    assert inc1 in [t["incident_id"] for t in top]
    hit = next(t for t in top if t["incident_id"] == inc1)
    assert "contamination" in hit["shared_categories"] and "residue" in hit["verified_cause"].lower()


# ---------------------------------------------------------------------- scenario 2
def test_at_s2_02_log_window_widens_the_range_and_the_rest_stays_unverified(replayed, inc2):
    s = replayed.s
    exp = json.loads((Path(config.ROOT) / "backend/src/zerotrace/synth/expected/s2.json").read_text())
    assert exp["log_widened_potential_range"] == [4410, 4730]

    def rows():
        return {(r.basis["from"], r.basis["to"], r.impact_status) for r in s.scalars(select(IncidentScope).where(
            IncidentScope.incident_id == inc2, IncidentScope.entity_type == "serial_range"))}
    assert rows() == {(4412, 4701, "potential"), (4000, 4411, "unverified"), (4702, 4999, "unverified")}
    with pytest.raises(PermissionDenied):
        attach_log_window(s, inc2, "R-L3-1207", "capper_head_4_torque", "exec.x", "EXEC")
    with pytest.raises(ValidationFailed):                                  # head 1 stayed in specification
        attach_log_window(s, inc2, "R-L3-1207", "capper_head_1_torque", "qi.rao", "QI")
    ev = attach_log_window(s, inc2, "R-L3-1207", "capper_head_4_torque", "qi.rao", "QI")
    assert ev.source_ref.startswith("quality_test:") and ev.ref_resolved and ev.source_kind == "process_log"
    assert (ev.data["serial_from"], ev.data["serial_to"]) == (4410, 4730)
    assert rows() == {(4410, 4730, "potential"), (4000, 4409, "unverified"), (4731, 4999, "unverified")}
    rng = s.scalars(select(IncidentScope).where(IncidentScope.incident_id == inc2, IncidentScope.entity_type == "serial_range",
                                                IncidentScope.impact_status == "potential")).one()
    assert (rng.basis["complaint_from"], rng.basis["complaint_to"]) == (4412, 4701)
    assert f"evidence:{ev.id}" in rng.basis["basis"]


def test_at_s2_03_check_plan_leads_with_torque_closure_lot_and_changeover(replayed, inc1, inc2):
    s = replayed.s
    p2 = P.create_plan(s, inc2, "qi.rao", "QI")
    assert p2["novel"] is False
    top3 = [i["code"] for i in p2["items"][:3]]
    assert set(top3) == {"PRC-01", "PKG-01", "EQP-01"} and top3[0] == "PRC-01"
    titles = " ".join(i["title"].lower() for i in p2["items"][:3])
    assert "torque" in titles and "closure" in titles and "changeover" in titles and "line" in titles
    assert all("R-L3-1207" in i["why"] or "L3" in i["why"] or "Line" in i["why"] or "closure" in i["why"].lower()
               or "changeover" in i["why"].lower() for i in p2["items"][:3])
    s.get(Incident, inc2).novelty_flag = True                              # at full volume this incident is flagged novel
    forced = P.build_plan(s, inc2)
    assert forced["novel"] is True and [i["code"] for i in forced["items"][:3]] == top3
    s.get(Incident, inc2).novelty_flag = False
    rank2 = next(i["rank"] for i in p2["items"] if i["code"] == "SUP-01")
    p1 = P.build_plan(s, inc1)
    rank1 = next(i["rank"] for i in p1["items"] if i["code"] == "SUP-01")
    assert rank1 <= 5 < 20 < rank2                                         # present, but much lower than scenario 1
    assert [h for h in hyps(s, inc2) if h == "supplier_change_control"] == []   # no shared supplier here


def test_at_s2_04_twelve_proactive_drafts_awaiting_approval_none_sent(replayed, inc2, policy):
    s = replayed.s
    exp = json.loads((Path(config.ROOT) / "backend/src/zerotrace/synth/expected/s2.json").read_text())
    assert s.query(Resolution).filter(Resolution.incident_id == inc2, Resolution.origin == "proactive").count() == 0
    remedies.propose_for_incident(s, inc2, policy)         # outreach is proposed on request, not by the pipeline
    pro = list(s.scalars(select(Resolution).where(Resolution.incident_id == inc2, Resolution.origin == "proactive")))
    refs = {s.get(Customer, r.customer_id).source_ref for r in pro}
    assert len(pro) == 12 and refs == set(exp["proactive_outreach_customers"])
    assert not refs & set(exp["complaining_customers_in_range"])
    for r in pro:
        assert r.rule_id == "R-040" and r.status == "proposed" and r.approved_by is None
        assert r.remedy_tier in ("0", "1") and "unverified" not in r.inputs["impact_status"]
        d = s.scalars(select(Draft).where(Draft.resolution_id == r.id)).one()
        assert d.kind == "proactive_outreach" and d.status == "draft" and d.sent_at is None
        assert "do not know yet whether your units are affected" in d.body
        assert not any(w.lower() in d.body.lower() for w in CAUSE_WORDS)
    assert s.scalars(select(Draft).where(Draft.status == "sent", Draft.incident_id == inc2)).first() is None
    assert len(remedies.propose_for_incident(s, inc2, policy)["proactive"]) == 0       # idempotent
    # customers whose serials are outside the widened range are not contacted
    bulk = s.scalars(select(Customer).where(Customer.source_ref.like("CUST-S2-B%"))).all()
    assert not {c.id for c in bulk} & {r.customer_id for r in pro}


# ---------------------------------------------------------------------- safety (FR-053)
def test_safety_complaint_opens_urgent_task_and_blocks_remedy_and_drafts(replayed, policy):
    s = replayed.s
    payload = {"source_id": "C-SAFE-1", "received_at": "2025-06-06 09:00:00", "customer_ref": "CUST-S1-N1",
               "product_ref": "Z", "batch_text": "B300", "serial_text": "", "channel": "phone",
               "text": "My child was ill and vomiting after drinking this"}
    out = ingest_and_process(s, payload, replayed.m, replayed.builder, replayed.res, source_system="replay")
    c = s.get(Complaint, out["complaint_id"])
    assert c.safety_flag
    task = s.scalars(select(ApprovalTask).where(ApprovalTask.complaint_id == c.id, ApprovalTask.kind == "safety_review")).one()
    assert task.urgent and task.status == "pending" and task.assigned_role == "QM"
    assert task.due_at - c.received_at == timedelta(hours=1)               # safety acknowledgement is due in 1 hour
    assert s.scalars(select(Alert).where(Alert.kind == "safety_escalation", Alert.complaint_id == c.id)).one().severity == "critical"
    res = s.scalars(select(Resolution).where(Resolution.complaint_id == c.id)).one()
    assert res.remedy_tier == "S" and res.rule_id == "R-001"
    assert "safety review" in remedies.blocked_reason(s, res)
    assert s.scalars(select(Draft).where(Draft.complaint_id == c.id)).first() is None        # no draft exists
    cust = s.get(Customer, c.customer_id)
    with pytest.raises(ApprovalRequired):
        drafts.make_draft(s, "acknowledgement", policy, complaint=c, customer=cust, resolution=res)
    with pytest.raises(ApprovalRequired):
        remedies.approve_resolution(s, res.id, "qm.iyer", "QM", "quick refund")
    from zerotrace.resolution import safety
    with pytest.raises(PermissionDenied):
        safety.acknowledge_safety(s, task.id, "csa.mehta", "CSA", "seen")
    safety.acknowledge_safety(s, task.id, "qm.iyer", "QM", "reviewed with QA; health authority contact per SOP")
    assert not safety.is_blocked(s, c.id)
    with pytest.raises(PermissionDenied):                                  # tier S is a QM decision, not a CSA one
        remedies.approve_resolution(s, res.id, "csa.mehta", "CSA", "ok")
    remedies.approve_resolution(s, res.id, "qm.iyer", "QM", "goodwill after review")
    assert res.status == "approved" and res.approved_by == "qm.iyer"
    if c.id:                                                               # any incident it joined is Critical
        from zerotrace.correlation.incidents import memberships
        for m in memberships(s, c.id):
            assert s.get(Incident, m.incident_id).risk_band == "Critical"
