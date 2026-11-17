"""FR-003 unresolved-link records and FR-001 SQL source."""
import csv
import sqlite3

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.errors import ValidationFailed
from zerotrace.ingestion.importer import import_complaints_sql
from zerotrace.ingestion.related import import_related, resolve_pending
from zerotrace.ingestion.sql_source import check_query
from zerotrace.models import (
    Batch,
    Complaint,
    Customer,
    Delivery,
    DeliveryLine,
    ImportJob,
    ImportReject,
    Line,
    Product,
    ProductionRun,
    QualityTest,
    Supplier,
    UnresolvedLink,
)


def write(path, head, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    return path


@pytest.fixture()
def db(engine):
    with Session(engine) as s:
        s.add_all([Product(code="P001", name="Cocoa", family="Dry"), Line(code="L1"),
                   Supplier(code="S-01", name="Acme"), Customer(source_ref="CUST-1", name="Alpha")])
        s.commit()
        yield s


def test_batch_with_unknown_run_loads_with_unresolved_record_then_resolves(db, tmp_path):
    f = write(tmp_path / "b.csv", ["product_code", "batch_code", "run_ref", "qty_units"],
              [["P001", "B-0401", "R-9", "100"], ["P001", "B402", "", "50"], ["P001", "B-0401", "R-9", "100"]])
    rep = import_related(db, "batch", f)
    assert (rep.read, rep.loaded, rep.unchanged, rep.held, rep.rejected) == (3, 2, 1, 0, 0) and rep.reconciles
    assert rep.loaded_with_unresolved == 1
    b = db.scalars(select(Batch).where(Batch.batch_code == "B401")).one()
    assert b.production_run_id is None                              # NULL, not invented
    u = db.scalars(select(UnresolvedLink)).one()
    assert (u.kind, u.missing_field, u.ref_value, u.status) == ("batch", "production_run_id", "R-9", "unresolved")
    assert u.resolved_entity_id == b.id
    assert resolve_pending(db) == {"resolved": 0, "still_unresolved": 1}
    import_related(db, "production_run", write(tmp_path / "r.csv", ["run_ref", "line_code"], [["R-9", "L1"]]))
    assert resolve_pending(db) == {"resolved": 1, "still_unresolved": 0}
    db.refresh(b)
    assert b.production_run_id == db.scalars(select(ProductionRun.id)).one()
    assert db.get(UnresolvedLink, u.id).status == "resolved"


def test_required_reference_unresolved_holds_the_row_and_loads_it_later(db, tmp_path):
    f = write(tmp_path / "d.csv", ["delivery_ref", "customer_ref", "ship_date"],
              [["D1", "CUST-1", "2025-01-02"], ["D2", "CUST-404", "2025-01-03"], ["D3", "CUST-1", "garbage"]])
    rep = import_related(db, "delivery", f)
    assert (rep.read, rep.loaded, rep.held, rep.rejected) == (3, 1, 1, 1) and rep.reconciles
    assert db.scalars(select(Delivery.delivery_ref)).all() == ["D1"]
    held = db.scalars(select(UnresolvedLink)).one()
    assert held.ref_value == "CUST-404" and held.raw_row["delivery_ref"] == "D2"   # content kept
    assert db.scalars(select(ImportReject)).one().reason.startswith("unparseable ship_date")
    db.add(Customer(source_ref="CUST-404", name="Late Customer"))
    db.commit()
    assert resolve_pending(db) == {"resolved": 1, "still_unresolved": 0}
    assert sorted(db.scalars(select(Delivery.delivery_ref)).all()) == ["D1", "D2"]


def test_delivery_lines_and_quality_tests_and_each_kind_loads_independently(db, tmp_path):
    import_related(db, "batch", write(tmp_path / "b.csv", ["product_code", "batch_code"], [["P001", "B401"]]))
    import_related(db, "delivery", write(tmp_path / "d.csv", ["delivery_ref", "customer_ref", "ship_date"],
                                         [["D1", "CUST-1", "2025-01-02"]]))
    rep = import_related(db, "delivery_line", write(
        tmp_path / "l.csv", ["delivery_ref", "product_code", "batch_code", "qty"],
        [["D1", "P001", "B401", "10"], ["D1", "P001", "B777", "5"], ["D9", "P001", "B401", "5"]]))
    assert (rep.loaded, rep.held) == (1, 2) and rep.reconciles
    assert len(db.scalars(select(DeliveryLine)).all()) == 1
    rep = import_related(db, "quality_test", write(
        tmp_path / "q.csv", ["kind", "product_code", "batch_code", "parameter", "value", "run_ref"],
        [["test", "P001", "B401", "viscosity", "5.1", ""], ["test", "P001", "B999", "viscosity", "5", ""],
         ["test", "", "", "ph", "7", ""]]))
    assert (rep.loaded, rep.loaded_with_unresolved, rep.rejected) == (2, 1, 1) and rep.reconciles
    assert len(db.scalars(select(QualityTest)).all()) == 2
    assert {u.kind for u in db.scalars(select(UnresolvedLink))} == {"delivery_line", "quality_test"}
    # re-import is idempotent
    again = import_related(db, "delivery", tmp_path / "d.csv")
    assert (again.loaded, again.unchanged) == (0, 1)


def test_corrective_action_updates_existing_complaint_or_is_held(db, tmp_path):
    db.add(Complaint(source_system="x", source_id="C1", raw_text="t", received_at=__import__("datetime").datetime(2024, 1, 1)))
    db.commit()
    rep = import_related(db, "corrective_action", write(
        tmp_path / "c.csv", ["complaint_source_id", "root_cause", "corrective_action", "effective"],
        [["C1", "worn seal", "replace seal", "yes"], ["C404", "x", "y", "no"]]))
    assert (rep.loaded, rep.held) == (1, 1) and rep.reconciles
    c = db.scalars(select(Complaint)).one()
    assert (c.root_cause_text, c.action_effective) == ("worn seal", True)


def test_missing_required_columns_block_the_file(db, tmp_path):
    with pytest.raises(ValidationFailed):
        import_related(db, "batch", write(tmp_path / "x.csv", ["batch_code"], [["B1"]]))
    with pytest.raises(ValidationFailed):
        import_related(db, "nonsense", tmp_path / "x.csv")


# ------------------------------------------------------------------ SQL source
@pytest.fixture()
def source_db(tmp_path):
    path = tmp_path / "legacy.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE tickets (tid TEXT, opened TEXT, cust TEXT, prod TEXT, batch TEXT, body TEXT)")
    con.executemany("INSERT INTO tickets VALUES (?,?,?,?,?,?)", [
        ("T1", "2024-03-04 09:00:00", "CUST-1", "P001", "B401", "Translucent particles after mixing"),
        ("T2", "2024-03-05 09:00:00", "CUST-1", "P001", "", "Taste flat and stale here"),
        ("T3", "bad date", "CUST-1", "P001", "", "this row has a bad date"),
    ])
    con.commit()
    con.close()
    return f"sqlite:///{path}"


SQL_PROFILE = {"source_system": "legacy-sql", "date_order": "iso", "columns": {
    "source_id": "tid", "received_at": "opened", "customer_ref": "cust", "product_ref": "prod",
    "batch_text": "batch", "description": "body"}}


def test_sql_source_imports_through_profile_and_reconciles(db, source_db):
    p = Product(code="P009", name="x")
    db.add(p)
    db.flush()
    db.add(Batch(batch_code="B401", product_id=db.scalars(select(Product.id).where(Product.code == "P001")).one()))
    db.commit()
    rep = import_complaints_sql(db, source_db, "SELECT * FROM tickets ORDER BY tid", SQL_PROFILE)
    assert (rep.read, rep.loaded, rep.rejected) == (3, 2, 1) and rep.reconciles
    assert db.scalars(select(Complaint.source_system).distinct()).all() == ["legacy-sql"]
    assert db.scalars(select(ImportReject.reason)).one().startswith("unparseable received_at")
    job = db.scalars(select(ImportJob)).one()
    assert job.params["query"].startswith("SELECT") and job.status == "done"
    again = import_complaints_sql(db, source_db, "SELECT * FROM tickets", SQL_PROFILE)
    assert again.unchanged == 2 and again.loaded == 0                  # idempotent


def test_sql_source_required_mapping_and_columns_are_enforced(db, source_db):
    with pytest.raises(ValidationFailed):
        import_complaints_sql(db, source_db, "SELECT tid, body FROM tickets", SQL_PROFILE)


@pytest.mark.parametrize("q", ["DELETE FROM tickets", "SELECT 1; DROP TABLE tickets", "UPDATE tickets SET a=1",
                               "", "PRAGMA table_info(tickets)", "WITH x AS (SELECT 1) DELETE FROM tickets"])
def test_sql_source_refuses_anything_but_one_select(q):
    with pytest.raises(ValidationFailed):
        check_query(q)
