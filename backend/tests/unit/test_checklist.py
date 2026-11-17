"""Recurring-risk checklist: sources, ordering, QM publish gate, ticking items (FR-076)."""
from datetime import datetime

import pytest
from sqlalchemy.orm import Session

from zerotrace.analytics import checklist as cl
from zerotrace.errors import Conflict, PermissionDenied, ValidationFailed
from zerotrace.models import (
    Batch,
    Capa,
    CheckTemplate,
    Complaint,
    ComplaintLabel,
    Evidence,
    EvidenceLink,
    Hypothesis,
    Incident,
    IncidentScope,
    Line,
    Product,
    ProductionRun,
)

NOW = datetime(2025, 6, 1)


@pytest.fixture()
def s(engine):
    with Session(engine) as session:
        line, other = Line(code="L3"), Line(code="L1")
        p = Product(code="Z", name="Z")
        session.add_all([line, other, p])
        session.flush()
        run = ProductionRun(run_ref="R1", line_id=line.id)
        run_other = ProductionRun(run_ref="R2", line_id=other.id)
        session.add_all([run, run_other])
        session.flush()
        session.add(Batch(batch_code="B1", product_id=p.id, production_run_id=run.id, produced_at=NOW))
        inc = Incident(title="Capper torque low", status="closed")
        session.add(inc)
        session.flush()
        session.add(IncidentScope(incident_id=inc.id, entity_type="production_run", entity_id=run.id,
                                  impact_status="potential"))
        h = Hypothesis(incident_id=inc.id, domain="equipment", statement="capper head 4 torque low",
                       state="verified", verified_by="qm.x", verified_at=NOW)
        ev = Evidence(source_ref="log:capper", weight="high", source_kind="process_log")
        session.add_all([h, ev])
        session.flush()
        session.add_all([EvidenceLink(hypothesis_id=h.id, evidence_id=ev.id, direction="supports", weight="high"),
                         Capa(incident_id=inc.id, hypothesis_id=h.id, status="verified",
                              description="capper head torque verification after changeover")])
        session.flush()
        session.info.update(inc=inc)
        yield session


def test_checklist_cites_the_incident_and_uses_the_capa_wording(s):
    c = cl.generate(s, "L3", "qi.rao", "QI", "2025-06")
    v = cl.view(s, c)
    assert c.status == "draft" and v["line"] == "L3"
    top = v["items"][0]
    assert top["text"] == "capper head torque verification after changeover"
    assert top["source_incident_id"] == s.info["inc"].id and top["basis"] == "verified"
    assert top["ranking"]["verified_cause"] is True


def test_another_line_does_not_get_the_item(s):
    assert cl.view(s, cl.generate(s, "L1", "qi.rao", "QI", "2025-06"))["items"] == []


def test_unverified_hypothesis_is_not_used(s):
    h = s.query(Hypothesis).one()
    h.state = "supported"
    h.verified_by = h.verified_at = None
    s.flush()
    assert cl.view(s, cl.generate(s, "L3", "qi.rao", "QI", "2025-06"))["items"] == []


def test_only_qm_publishes_and_only_published_items_can_be_ticked(s):
    c = cl.generate(s, "L3", "qi.rao", "QI", "2025-06")
    item = cl.view(s, c)["items"][0]["id"]
    with pytest.raises(Conflict):
        cl.mark_done(s, item, "ps.kumar", "PS", "checked")
    with pytest.raises(PermissionDenied):
        cl.publish(s, c.id, "qi.rao", "QI")
    cl.publish(s, c.id, "qm.nair", "QM")
    with pytest.raises(ValidationFailed):
        cl.mark_done(s, item, "ps.kumar", "PS", "  ")
    with pytest.raises(PermissionDenied):
        cl.mark_done(s, item, "exec.x", "EXEC", "ok")
    done = cl.mark_done(s, item, "ps.kumar", "PS", "torque 1.4 after changeover")
    assert done.done_by == "ps.kumar" and done.done_note == "torque 1.4 after changeover"
    assert cl.view(s, c)["approved_by"] == "qm.nair"


def test_regenerating_a_draft_replaces_it_and_unknown_line_is_refused(s):
    first = cl.generate(s, "L3", "qi.rao", "QI", "2025-06")
    second = cl.generate(s, "L3", "qi.rao", "QI", "2025-06")
    assert s.get(cl.Checklist, first.id) is None and second.id != first.id
    with pytest.raises(ValidationFailed):
        cl.generate(s, "NOPE", "qi.rao", "QI")
    with pytest.raises(PermissionDenied):
        cl.generate(s, "L3", "ps.kumar", "PS")


def _chronic_z(s, n=3):
    """n packaging complaints on product Z over distinct batches in the last year, plus a library check."""
    z = s.query(Product).one()
    s.add(CheckTemplate(code="PKG-01", domain="packaging", title="Check seal integrity", status="approved",
                        symptoms={"packaging": 0.9}))
    for i in range(n):
        c = Complaint(source_id=f"ch{i}", received_at=datetime(2025, 5, 1 + i), raw_text="x", product_id=z.id,
                      reported_batch_text=f"B{i + 1}")
        s.add(c)
        s.flush()
        s.add(ComplaintLabel(complaint_id=c.id, taxonomy_version="v1", label="packaging", is_primary=True,
                             source="human", confidence=1.0))
    s.flush()


def test_chronic_product_on_the_line_gives_a_chronic_item_ranked_below_a_verified_cause(s):
    _chronic_z(s)
    v = cl.view(s, cl.generate(s, "L3", "qi.rao", "QI", "2025-06"))
    assert [i["basis"] for i in v["items"]] == ["verified", "chronic"]
    chronic_item = v["items"][1]
    assert chronic_item["check_code"] == "PKG-01" and chronic_item["source_incident_id"] is None
    assert "product Z has 3 packaging complaints" in chronic_item["text"]
    assert chronic_item["ranking"]["score"] == 3 and chronic_item["ranking"]["verified_cause"] is False
    assert v["items"][0]["ranking"]["score"] > chronic_item["ranking"]["score"]


def test_chronic_item_needs_the_product_on_the_line_and_enough_complaints(s):
    _chronic_z(s, n=2)
    assert cl.view(s, cl.generate(s, "L1", "qi.rao", "QI", "2025-06"))["items"] == []   # Z not made on L1
    v = cl.view(s, cl.generate(s, "L3", "qi.rao", "QI", "2025-06"))
    assert [i["basis"] for i in v["items"]] == ["verified"]                              # only 2 complaints left
