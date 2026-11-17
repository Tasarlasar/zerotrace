"""Drafts, the LLM gateway fact lock, and the human-only send path (FR-054, TRD 13.4)."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import config
from zerotrace.errors import ApprovalRequired, PermissionDenied, ValidationFailed
from zerotrace.models import Alert, ApprovalTask, Complaint, Customer, Product, Resolution
from zerotrace.notifications import mailbox
from zerotrace.resolution import drafts
from zerotrace.resolution import llm_gateway as llm
from zerotrace.resolution import policy as pol

POLICY = pol.Policy(config.load_yaml("policy"), 1)
NOW = datetime(2025, 7, 1, 10, 0)


@pytest.fixture()
def world(engine):
    with Session(engine) as s:
        p = Product(code="P1", name="Product P1", unit_value=40.0)
        cu = Customer(source_ref="CU1", name="Customer One", contact="one@example.com")
        s.add_all([p, cu])
        s.flush()
        c = Complaint(source_id="C-1", received_at=NOW, raw_text="odd powder", customer_id=cu.id, product_id=p.id)
        s.add(c)
        s.flush()
        r = Resolution(complaint_id=c.id, customer_id=cu.id, remedy_tier="1", status="proposed")
        s.add(r)
        s.flush()
        s.info.update(c=c, cu=cu, r=r)
        yield s


def mk(s, kind="acknowledgement", gateway=None):
    return drafts.make_draft(s, kind, POLICY, complaint=s.info["c"], customer=s.info["cu"],
                             resolution=s.info["r"], gateway=gateway, now=NOW)


def test_template_draft_uses_verified_fields_and_names_the_next_update(world):
    d = mk(world)
    assert d.generator == "template" and d.status == "draft" and d.body == d.template_body
    assert "Customer One" in d.body and "Product P1" in d.body and "C-1" in d.body
    assert "by 04 July 2025" in d.body                      # 3 business days after Tue 1 July
    assert d.subject.startswith("We have received")
    assert d.facts["ai_generated"] is False


def test_default_gateway_is_template_only_and_works_offline(monkeypatch):
    monkeypatch.delenv("ZT_LLM", raising=False)
    assert isinstance(llm.get_gateway(), llm.NullGateway)
    monkeypatch.setenv("ZT_LLM", "ollama")
    assert isinstance(llm.get_gateway(), llm.OllamaGateway)
    off = llm.OllamaGateway(url="http://127.0.0.1:1/api/generate", timeout=1.0)      # nothing listens
    assert off.reword("hello 1", {}) is None
    body, gen, note = llm.render("hello 1", {}, off)
    assert (body, gen) == ("hello 1", "template") and "unavailable" in note


def test_fact_lock_accepts_rewording_that_keeps_every_fact(world):
    gw = llm.StubGateway(lambda t: t.replace("Thank you for telling us", "Thanks so much for letting us know"))
    d = mk(world, gateway=gw)
    assert d.generator == "llm:stub" and d.facts["ai_generated"] is True
    assert d.body != d.template_body and "C-1" in d.body and "04 July 2025" in d.body


@pytest.mark.parametrize("bad", [
    lambda t: t.replace("04 July 2025", "02 July 2025"),                  # changed a date
    lambda t: t.replace("C-1", "C-9"),                                    # changed an identifier
    lambda t: t + " We will refund 500 today.",                           # invented number
    lambda t: t.replace("C-1", ""),                                       # dropped a fact
    lambda t: t + " The problem was caused by a supplier change.",        # asserts a cause
    lambda t: "",                                                         # empty
])
def test_fact_lock_rejects_unsafe_rewording_and_falls_back_to_the_template(world, bad):
    d = mk(world, gateway=llm.StubGateway(bad))
    assert d.generator == "template" and d.body == d.template_body
    assert "rejected" in d.facts["note"] or "template" in d.facts["note"]


def test_a_failing_gateway_never_blocks_a_draft(world):
    def boom(_):
        raise RuntimeError("model crashed")
    d = mk(world, gateway=llm.StubGateway(boom))
    assert d.generator == "template" and "failed" in d.facts["note"]


def test_llm_output_is_audited_with_hashes_not_text(world):
    from zerotrace.models import AuditEvent
    mk(world, gateway=llm.StubGateway(lambda t: t))
    ev = world.scalars(select(AuditEvent).where(AuditEvent.action == "ai.output")).one()
    assert set(ev.after) == {"model", "prompt_sha", "output_sha", "accepted", "reason"} and ev.after["accepted"]


def test_send_needs_a_recorded_approver_and_writes_only_to_the_mailbox(world, tmp_path):
    d = mk(world)
    with pytest.raises(ApprovalRequired):
        drafts.send_approved(world, d.id, "csa.mehta", "CSA", directory=tmp_path)
    with pytest.raises(PermissionDenied):
        drafts.approve_draft(world, d.id, "exec.x", "EXEC")
    drafts.approve_draft(world, d.id, "csa.mehta", "CSA")
    assert d.approved_by == "csa.mehta"
    drafts.send_approved(world, d.id, "csa.mehta", "CSA", directory=tmp_path)
    assert d.status == "sent" and [p.name for p in tmp_path.glob("*.eml")] == [f"{d.id}.eml"]
    with pytest.raises(ApprovalRequired):                                # cannot be sent twice
        drafts.send_approved(world, d.id, "csa.mehta", "CSA", directory=tmp_path)


def test_send_failure_retries_three_times_then_marks_failed_and_keeps_the_draft(world, tmp_path, monkeypatch):
    d = mk(world)
    drafts.approve_draft(world, d.id, "csa.mehta", "CSA")
    calls, naps = [], []

    def broken(*a, **k):
        calls.append(1)
        raise OSError("disk full")
    monkeypatch.setattr(mailbox, "write_eml", broken)
    out = drafts.send_approved(world, d.id, "csa.mehta", "CSA", directory=tmp_path, sleep=naps.append)
    assert out.status == "send_failed" and len(calls) == 3 and naps == [2, 4] and "disk full" in out.send_error
    assert out.body and world.scalars(select(Alert).where(Alert.kind == "send_failed", Alert.target_role == "CSA")).one()


def test_missing_contact_creates_a_csa_task_and_keeps_the_remedy_proposed(world, tmp_path):
    world.info["cu"].contact = None
    d = mk(world)
    drafts.approve_draft(world, d.id, "csa.mehta", "CSA")
    with pytest.raises(ValidationFailed):
        drafts.send_approved(world, d.id, "csa.mehta", "CSA", directory=tmp_path)
    t = world.scalars(select(ApprovalTask).where(ApprovalTask.kind == "obtain_contact")).one()
    assert t.assigned_role == "CSA" and world.info["r"].needs_contact and world.info["r"].status == "proposed"
    assert list(tmp_path.glob("*.eml")) == []
    with pytest.raises(ValidationFailed):
        drafts.send_approved(world, d.id, "csa.mehta", "CSA", directory=tmp_path)
    assert world.query(ApprovalTask).filter_by(kind="obtain_contact").count() == 1


def test_remedy_offer_cannot_be_sent_until_its_remedy_is_approved(world, tmp_path):
    d = mk(world, "remedy_offer")
    assert "do not need to send proof" in d.body and "replace the affected units" in d.body
    drafts.approve_draft(world, d.id, "csa.mehta", "CSA")
    with pytest.raises(ApprovalRequired):
        drafts.send_approved(world, d.id, "csa.mehta", "CSA", directory=tmp_path)
    world.info["r"].status = "approved"
    assert drafts.send_approved(world, d.id, "csa.mehta", "CSA", directory=tmp_path).status == "sent"


def test_unknown_kind_and_every_template_renders(world):
    with pytest.raises(ValidationFailed):
        mk(world, "nonsense")
    for kind in drafts.KINDS:
        assert mk(world, kind).body.strip()


def test_mailbox_file_has_headers(tmp_path):
    p = mailbox.write_eml("d1", "a@b.c", "Subj", "Body text 1", "csa.mehta", tmp_path)
    t = p.read_text()
    assert "To: a@b.c" in t and "X-ZeroTrace-Approved-By: csa.mehta" in t and "Body text 1" in t
    assert datetime.now() - timedelta(minutes=1) < datetime.fromtimestamp(p.stat().st_mtime)
