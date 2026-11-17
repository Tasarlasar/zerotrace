import csv

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.errors import ValidationFailed
from zerotrace.ingestion import mapping
from zerotrace.ingestion.importer import Resolvers, import_complaints, ingest_payload
from zerotrace.models import (
    AuditEvent,
    Batch,
    Complaint,
    ComplaintBatchLink,
    Customer,
    ImportReject,
    Product,
)

PROFILE = {"source_system": "unit-csv", "date_order": "dmy", "columns": {
    "source_id": "Ref", "received_at": "Date", "customer_ref": "Customer", "product_ref": "Product",
    "batch_text": "Batch", "description": "Text", "root_cause": "Cause"}}
HEAD = ["Ref", "Date", "Customer", "Product", "Batch", "Text", "Cause"]


@pytest.fixture()
def db(engine):
    with Session(engine) as s:
        p = Product(code="P001", name="Cocoa Mix", family="Dry mixes")
        s.add_all([p, Customer(source_ref="CUST-1", name="Alpha Foods")])
        s.flush()
        s.add(Batch(batch_code="B401", product_id=p.id))
        s.commit()
        yield s


def write(path, rows, head=HEAD):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    return path


GOOD = [
    ["R1", "04/03/2024", "CUST-1", "P001", "B-0401", "Translucent particles after mixing", "Supplier"],
    ["R2", "05/03/2024", "CUST-1", "Product P001", "", "Taste is flat and stale", ""],
    ["R3", "31/12/2999", "CUST-1", "P001", "", "future dated row here", ""],
    ["R4", "not a date", "CUST-1", "P001", "", "bad date row here", ""],
    ["R5", "06/03/2024", "CUST-1", "P001", "", "   ", ""],
    ["R6", "06/03/2024", "CUST-1", "NOPE-99", "", "unknown product row", ""],
    ["R7", "07/03/2024", "Unknown Corp", "P001", "", "customer is not known here", ""],
]


def test_import_reconciles_and_rejects_with_reasons(db, tmp_path):
    rep = import_complaints(db, write(tmp_path / "a.csv", GOOD), PROFILE, chunk=3)
    assert (rep.read, rep.loaded, rep.rejected) == (7, 3, 4)
    assert rep.reconciles
    reasons = [r.reason for r in db.scalars(select(ImportReject))]
    assert any("future" in r or "outside" in r for r in reasons)
    assert any("unparseable" in r for r in reasons)
    assert any("empty description" in r for r in reasons)
    assert any("product" in r for r in reasons)
    assert db.scalar(select(func.count()).select_from(Complaint)) == rep.loaded


def test_raw_text_lineage_and_nulls_not_imputed(db, tmp_path):
    import_complaints(db, write(tmp_path / "a.csv", GOOD), PROFILE)
    c1 = db.scalars(select(Complaint).where(Complaint.source_id == "R1")).one()
    c2 = db.scalars(select(Complaint).where(Complaint.source_id == "R2")).one()
    c7 = db.scalars(select(Complaint).where(Complaint.source_id == "R7")).one()
    assert c1.raw_text == "Translucent particles after mixing"        # stored unmodified
    assert c1.received_at.day == 4 and c1.received_at.month == 3      # DD/MM/YYYY per profile
    assert c1.received_at_raw == "04/03/2024" and c1.import_job_id and c1.source_row_number == 2
    assert c2.reported_batch_text is None                             # blank stays NULL (NFR-019)
    assert db.scalars(select(ComplaintBatchLink).where(ComplaintBatchLink.complaint_id == c2.id)).first() is None
    assert c7.customer_id is None and c7.customer_text_raw == "Unknown Corp"
    link = db.scalars(select(ComplaintBatchLink).where(ComplaintBatchLink.complaint_id == c1.id)).one()
    assert link.method == "reported_exact" and link.status == "candidate"   # normalised B-0401 -> B401
    assert c1.dq_score > c2.dq_score                                  # batch present scores higher


def test_idempotent_reimport_and_diff_audit(db, tmp_path):
    import_complaints(db, write(tmp_path / "a.csv", GOOD), PROFILE)
    again = import_complaints(db, write(tmp_path / "b.csv", GOOD), PROFILE)
    assert again.loaded == 0 and again.unchanged == 3 and again.rejected == 4
    changed = [r[:] for r in GOOD]
    changed[1][6] = "Filler calibration"            # root cause added for R2
    changed[0][5] = "Edited description"            # raw text must stay immutable
    rep = import_complaints(db, write(tmp_path / "c.csv", changed), PROFILE)
    assert rep.updated == 1 and rep.reconciles
    r2 = db.scalars(select(Complaint).where(Complaint.source_id == "R2")).one()
    assert r2.root_cause_text == "Filler calibration"
    ev = [e for e in db.scalars(select(AuditEvent)) if e.action == "complaint.reimport_update"][0]
    assert ev.before["root_cause_text"] == "None" and ev.after["root_cause_text"] == "Filler calibration"
    r1 = db.scalars(select(Complaint).where(Complaint.source_id == "R1")).one()
    assert r1.raw_text == "Translucent particles after mixing"
    assert any("immutable" in r.reason for r in db.scalars(select(ImportReject)))
    assert audit.verify_chain(db)[0]
    assert db.scalar(select(func.count()).select_from(Complaint)) == 3


def test_missing_required_column_blocks_import(db, tmp_path):
    f = write(tmp_path / "x.csv", [["R1", "04/03/2024", "P001", "text here ok"]],
              head=["Ref", "Date", "Product", "Other"])
    with pytest.raises(ValidationFailed, match="required columns missing"):
        import_complaints(db, f, PROFILE)
    assert db.scalar(select(func.count()).select_from(Complaint)) == 0


def test_profile_validation_and_reuse(db, tmp_path):
    with pytest.raises(ValidationFailed, match="required fields are not mapped"):
        mapping.validate_mapping({"columns": {"source_id": "Ref"}})
    with pytest.raises(ValidationFailed):
        mapping.validate_mapping({"columns": {**PROFILE["columns"], "bogus": "x"}})
    mapping.save_profile(db, "unit", PROFILE)
    db.commit()
    prof = mapping.load_profile(db, "unit")
    # same layout, second file, no edits
    rep = import_complaints(db, write(tmp_path / "second.csv", [GOOD[1]]), prof)
    assert rep.loaded == 1


def test_xlsx_import(db, tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEAD)
    ws.append(["X1", "04/03/2024", "CUST-1", "P001", "B401", "Seal torn on arrival of pack", None])
    p = tmp_path / "f.xlsx"
    wb.save(p)
    rep = import_complaints(db, p, PROFILE)
    assert rep.loaded == 1 and rep.reconciles


def test_api_ingest_is_idempotent(db):
    res = Resolvers(db)
    payload = {"source_id": "API-1", "received_at": "2024-03-04 10:00:00", "customer_ref": "CUST-1",
               "product_ref": "P001", "batch_text": "", "text": "Cap loose and leaked everywhere"}
    first = ingest_payload(db, payload, res)
    second = ingest_payload(db, payload, res)
    assert first.status == "loaded" and second.status == "unchanged"
    assert first.complaint_id == second.complaint_id
    assert db.scalar(select(func.count()).select_from(Complaint)) == 1
    with pytest.raises(ValidationFailed):
        ingest_payload(db, {**payload, "source_id": ""}, res)
