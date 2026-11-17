import uuid
from datetime import datetime

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from zerotrace import models as m

TRD_ENTITIES = {
    "customer", "product", "line", "supplier", "material_lot", "production_run", "run_material",
    "batch", "serial_range", "delivery", "delivery_line", "quality_test", "complaint",
    "complaint_batch_link", "complaint_label", "incident", "incident_complaint",
    "incident_scope", "hypothesis", "evidence", "evidence_link", "check_template", "check_task",
    "capa", "resolution", "approval", "draft", "alert", "checklist", "checklist_item",
    "import_job", "import_reject", "mapping_profile", "config_version", "user", "session",
    "audit_event", "schema_version",
}


def _product(s, code=None):
    code = code or f"P-{uuid.uuid4().hex[:8]}"
    p = m.Product(code=code, name=code)
    s.add(p)
    s.flush()
    return p


def test_all_trd_entities_exist(engine):
    assert TRD_ENTITIES <= set(inspect(engine).get_table_names())


def test_provenance_columns_on_domain_tables(engine):
    cols = {c["name"] for c in inspect(engine).get_columns("complaint")}
    assert {"source_system", "source_id", "import_job_id", "created_at", "updated_at"} <= cols


def test_foreign_keys_on_and_violation_raises(engine):
    with engine.connect() as c:
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
    with Session(engine) as s:
        s.add(m.Batch(batch_code="B1", product_id="nope"))
        with pytest.raises(IntegrityError):
            s.commit()


def test_duplicate_product_batch_raises_but_same_code_other_product_ok(engine):
    with Session(engine) as s:
        p1, p2 = _product(s, "P1"), _product(s, "P2")
        s.add(m.Batch(batch_code="B1", product_id=p1.id))
        s.add(m.Batch(batch_code="B1", product_id=p2.id))
        s.commit()
        s.add(m.Batch(batch_code="B1", product_id=p1.id))
        with pytest.raises(IntegrityError):
            s.commit()


def test_duplicate_complaint_source_raises(engine):
    with Session(engine) as s:
        for _ in range(2):
            s.add(m.Complaint(source_system="x", source_id="1", received_at=datetime.now(),
                              raw_text="t"))
        with pytest.raises(IntegrityError):
            s.commit()


def test_complaint_raw_text_is_immutable(engine):
    with Session(engine) as s:
        c = m.Complaint(received_at=datetime.now(), raw_text="original")
        s.add(c)
        s.commit()
        c.raw_text = "edited"
        with pytest.raises(Exception, match="immutable"):
            s.commit()


def _link(s, **kw):
    p = _product(s)
    b = m.Batch(batch_code="B1", product_id=p.id)
    c = m.Complaint(received_at=datetime.now(), raw_text="t")
    s.add_all([b, c])
    s.flush()
    return m.ComplaintBatchLink(complaint_id=c.id, batch_id=b.id, method="test", **kw)


def test_gate_h1_confirmed_link_requires_human_decider(engine):
    with Session(engine) as s:
        s.add(_link(s, status="confirmed"))
        with pytest.raises(IntegrityError):
            s.commit()
    with Session(engine) as s:
        s.add(_link(s, status="confirmed", decided_by="qi1", decided_at=datetime.now()))
        s.commit()


def test_candidate_link_needs_no_decider_and_status_is_constrained(engine):
    with Session(engine) as s:
        s.add(_link(s, status="candidate", score=0.4, alternatives=[{"batch": "B2"}]))
        s.commit()
    with Session(engine) as s:
        s.add(_link(s, status="auto-confirmed"))
        with pytest.raises(IntegrityError):
            s.commit()


def _incident(s):
    i = m.Incident(title="t")
    s.add(i)
    s.flush()
    return i


def test_gate_h3_verified_hypothesis_needs_verifier(engine):
    with Session(engine) as s:
        i = _incident(s)
        s.add(m.Hypothesis(incident_id=i.id, statement="x", state="verified"))
        with pytest.raises(IntegrityError):
            s.commit()
    with Session(engine) as s:
        i = _incident(s)
        s.add(m.Hypothesis(incident_id=i.id, statement="x", state="verified",
                           verified_by="qm1", verified_at=datetime.now()))
        s.commit()


def test_gate_h3_evidence_needs_source_ref(engine):
    with Session(engine) as s:
        s.add(m.Evidence(source_ref=""))
        with pytest.raises(IntegrityError):
            s.commit()
    with Session(engine) as s:
        s.add(m.Evidence(source_ref="lab:report-1"))
        s.commit()


def test_scope_impact_status_constrained(engine):
    with Session(engine) as s:
        i = _incident(s)
        s.add(m.IncidentScope(incident_id=i.id, entity_type="batch", entity_id="x",
                              impact_status="assumed-fine"))
        with pytest.raises(IntegrityError):
            s.commit()


def test_init_db_is_idempotent_and_records_version(engine):
    from zerotrace.db import init_db

    init_db(engine)
    with Session(engine) as s:
        assert s.query(m.SchemaVersion).count() == 1
