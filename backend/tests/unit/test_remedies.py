"""Remedy authority, tiers, flags and the resolution state machine (TRD 9; FR-051..058; gate H2)."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import config, rbac
from zerotrace.errors import ApprovalRequired, PermissionDenied, ValidationFailed
from zerotrace.models import (
    Approval,
    ApprovalTask,
    Batch,
    Complaint,
    Customer,
    Delivery,
    DeliveryLine,
    Draft,
    Incident,
    IncidentComplaint,
    Product,
    Resolution,
)
from zerotrace.resolution import policy as pol
from zerotrace.resolution import remedies
from zerotrace.trace import batch_candidates as bc

POLICY = pol.Policy(config.load_yaml("policy"), 1)
NOW = datetime(2025, 7, 1, 10, 0)


@pytest.fixture()
def world(engine):
    with Session(engine) as s:
        p = Product(code="P1", name="Product P1", unit_value=40.0)
        cu = Customer(source_ref="CU1", name="Customer One", contact="one@example.com")
        s.add_all([p, cu])
        s.flush()
        inc = Incident(title="inc", status="investigating")
        s.add(inc)
        s.flush()
        s.info.update(p=p, cu=cu, inc=inc, n=0)
        yield s


def complaint(s, text="powder looks odd", safety=False, days=0, incident=True, customer=None):
    s.info["n"] += 1
    c = Complaint(source_id=f"C-{s.info['n']}", received_at=NOW - timedelta(days=days), raw_text=text,
                  customer_id=(customer or s.info["cu"]).id, product_id=s.info["p"].id, safety_flag=safety)
    s.add(c)
    s.flush()
    if incident:
        s.add(IncidentComplaint(incident_id=s.info["inc"].id, complaint_id=c.id, membership="member",
                                link_score=0.8))
        s.flush()
    return c


def test_tier_1_in_an_open_incident_is_recommended_and_blocked(world):
    c = complaint(world)
    r = remedies.propose_for_complaint(world, c.id, POLICY, now=NOW)
    assert (r.remedy_tier, r.status, r.rule_id, r.proposed_by) == ("1", "proposed", "R-011", "system")
    assert "awaiting approval" in remedies.blocked_reason(world, r)
    assert {d.kind for d in world.scalars(select(Draft).where(Draft.resolution_id == r.id))} == {
        "acknowledgement", "remedy_offer"}
    assert remedies.propose_for_complaint(world, c.id, POLICY, now=NOW).id == r.id        # idempotent


def test_csa_cannot_approve_tier_2_and_nothing_changes(world):
    c = complaint(world)
    r = remedies.propose_for_complaint(world, c.id, POLICY, value=500.0, now=NOW)
    assert (r.remedy_tier, r.rule_id) == ("2", "R-020")
    with pytest.raises(PermissionDenied) as e:
        remedies.approve_resolution(world, r.id, "csa.mehta", "CSA", "fine")
    assert e.value.status == 403 and "remedy.approve.2" in e.value.details["required"]
    assert r.status == "proposed" and r.approved_by is None
    assert world.scalars(select(Approval)).first() is None
    remedies.approve_resolution(world, r.id, "qm.iyer", "QM", "goodwill")
    assert r.status == "approved" and r.approved_by == "qm.iyer"


def test_nobody_approves_their_own_proposal(world):
    c = complaint(world)
    r = remedies.propose_for_complaint(world, c.id, POLICY, actor="csa.mehta", now=NOW)
    with pytest.raises(PermissionDenied):
        remedies.approve_resolution(world, r.id, "csa.mehta", "CSA", "mine")
    remedies.approve_resolution(world, r.id, "csa.other", "CSA", "reviewed")


def test_tier_3_needs_qm_and_a_commercial_authority_which_no_role_holds_yet(world):
    assert not any(rbac.can(role, "remedy.approve.commercial") for role in rbac.PERMISSIONS)
    r = remedies.propose_for_complaint(world, complaint(world).id, POLICY, value=5000.0, now=NOW)
    assert r.remedy_tier == "3"
    with pytest.raises(PermissionDenied):
        remedies.approve_resolution(world, r.id, "csa.mehta", "CSA", "no")
    remedies.approve_resolution(world, r.id, "qm.iyer", "QM", "QM agrees")
    assert r.status == "proposed" and r.approved_by is None                      # still blocked
    assert world.scalars(select(Approval).where(Approval.resolution_id == r.id)).one().role == "QM"
    with pytest.raises(ApprovalRequired):
        remedies.advance(world, r.id, "offered", "csa.mehta", "CSA", "phoned")


def test_repeat_claimant_and_value_mismatch_flag_but_never_reject(world):
    for d in (60, 30, 10):
        complaint(world, days=d, incident=False)
    c = complaint(world)
    b = Batch(batch_code="B1", product_id=world.info["p"].id)
    world.add(b)
    world.flush()
    dl = Delivery(delivery_ref="D1", customer_id=world.info["cu"].id, ship_date=NOW - timedelta(days=20))
    world.add(dl)
    world.flush()
    world.add(DeliveryLine(delivery_id=dl.id, batch_id=b.id, qty=1, value=10.0))
    bc.record_reported_link(world, c, b.id, "B1")
    r = remedies.propose_for_complaint(world, c.id, POLICY, value=40.0, now=NOW)
    assert {f["flag"] for f in r.flags} == {"repeat_claimant", "value_mismatch"}
    assert r.remedy_tier == "1" and r.status == "proposed"                       # tier unchanged, still created
    assert r.inputs["claims_90d"] == 4 and r.inputs["delivered_value"] == 10.0


def test_no_matching_rule_gives_tier_0_and_a_manual_review_task(world):
    c = complaint(world, incident=False)
    r = remedies.propose_for_complaint(world, c.id, POLICY, now=NOW)
    assert (r.remedy_tier, r.rule_id) == ("0", None)
    t = world.scalars(select(ApprovalTask).where(ApprovalTask.kind == "manual_review")).one()
    assert t.resolution_id == r.id and t.assigned_role == "CSA"


def test_safety_flag_is_tier_s_with_urgent_task_and_no_drafts(world):
    c = complaint(world, "child ill after eating", safety=True, incident=False)
    r = remedies.propose_for_complaint(world, c.id, POLICY, now=NOW)
    assert (r.remedy_tier, r.rule_id) == ("S", "R-001")
    t = world.scalars(select(ApprovalTask).where(ApprovalTask.kind == "safety_review")).one()
    assert t.urgent and t.due_at == c.received_at + timedelta(hours=1)
    assert world.scalars(select(Draft)).first() is None
    with pytest.raises(ApprovalRequired):
        remedies.approve_resolution(world, r.id, "qm.iyer", "QM", "refund")


def test_state_machine_offer_accept_fulfil_close_and_decline(world):
    r = remedies.propose_for_complaint(world, complaint(world).id, POLICY, now=NOW)
    remedies.approve_resolution(world, r.id, "csa.mehta", "CSA", "ok")
    with pytest.raises(ValidationFailed):                                        # needs a sent offer or a note
        remedies.advance(world, r.id, "offered", "csa.mehta", "CSA")
    with pytest.raises(ValidationFailed):                                        # cannot skip states
        remedies.advance(world, r.id, "fulfilled", "csa.mehta", "CSA", "x")
    with pytest.raises(PermissionDenied):
        remedies.advance(world, r.id, "offered", "exec.x", "EXEC", "x")
    remedies.advance(world, r.id, "offered", "csa.mehta", "CSA", "phoned the customer")
    remedies.advance(world, r.id, "declined", "csa.mehta", "CSA", "customer does not want one")
    assert r.customer_response == "customer does not want one"
    remedies.advance(world, r.id, "closed", "csa.mehta", "CSA", "documented decline")
    assert r.status == "closed"
    with pytest.raises(ValidationFailed):
        remedies.waive(world, r.id, "qm.iyer", "QM", "already closed")


def test_reject_and_waive_need_authority_and_a_reason(world):
    r = remedies.propose_for_complaint(world, complaint(world).id, POLICY, now=NOW)
    with pytest.raises(PermissionDenied):
        remedies.reject_resolution(world, r.id, "exec.x", "EXEC", "no")
    with pytest.raises(ValidationFailed):
        remedies.reject_resolution(world, r.id, "csa.mehta", "CSA", "")
    remedies.reject_resolution(world, r.id, "csa.mehta", "CSA", "duplicate of another claim")
    assert r.status == "rejected"
    r2 = remedies.propose_for_complaint(world, complaint(world).id, POLICY, now=NOW)
    with pytest.raises(PermissionDenied):
        remedies.waive(world, r2.id, "csa.mehta", "CSA", "x")
    with pytest.raises(ValidationFailed):
        remedies.waive(world, r2.id, "qm.iyer", "QM", " ")
    remedies.waive(world, r2.id, "qm.iyer", "QM", "customer withdrew")
    assert (r2.status, r2.waived_by) == ("waived", "qm.iyer")


def test_complaint_without_a_resolved_customer_gets_a_review_task_not_a_remedy(world):
    c = complaint(world, incident=False)
    c.customer_id = None
    world.flush()
    assert remedies.propose_for_complaint(world, c.id, POLICY, now=NOW) is None
    assert world.scalars(select(ApprovalTask).where(ApprovalTask.kind == "manual_review")).one()
    assert world.scalars(select(Resolution)).first() is None
