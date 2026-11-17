import json

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace import models as m
from zerotrace.db import init_db, make_engine
from zerotrace.errors import ValidationFailed
from zerotrace.synth.loader import seed


@pytest.fixture()
def seeded(tmp_path, synth_dir):
    eng = make_engine(f"sqlite:///{tmp_path / 'seed.db'}")
    result = seed(eng, "all", reset=True, directory=synth_dir)
    yield eng, result
    eng.dispose()


def count(eng, model):
    with Session(eng) as s:
        return s.scalar(select(func.count()).select_from(model))


def test_row_counts_match_generator_manifest(seeded, synth_dir):
    eng, result = seeded
    gen = json.loads((synth_dir / "manifest.json").read_text())["row_counts"]
    loaded = {k: sum(v.get(k, 0) for v in result["loaded"].values()) for k in
              {k for v in result["loaded"].values() for k in v}}
    assert loaded["customers"] == gen["customers"]
    assert loaded["batches"] == gen["batches"]
    assert loaded["deliveries"] == gen["deliveries"] == loaded["delivery_lines"]
    assert loaded["quality_tests"] == gen["quality_tests"]
    assert loaded["lots"] == gen["lots"] and loaded["runs"] == gen["runs"]
    # complaints either load or are recorded as rejects; nothing silently dropped
    assert loaded["complaints"] + loaded["import_rejects"] == gen["complaints"]
    assert count(eng, m.Complaint) == loaded["complaints"]
    assert count(eng, m.ImportReject) == loaded["import_rejects"] > 0


def test_scenario_reference_data_is_present(seeded):
    eng, _ = seeded
    with Session(eng) as s:
        lot = s.scalars(select(m.MaterialLot).where(m.MaterialLot.lot_code == "L-7701")).one()
        assert s.get(m.Supplier, lot.supplier_id).code == "S-07"
        runs = {r.run_ref for r in s.scalars(select(m.ProductionRun).join(
            m.RunMaterial).where(m.RunMaterial.material_lot_id == lot.id))}
        assert runs == {"R-L1-0912", "R-L2-0455"}
        assert s.scalars(select(m.SupplierChange)).one().notice_ref == "SCN-S07-0031"


def test_no_complaint_batch_links_are_created_by_loading(seeded):
    eng, _ = seeded
    assert count(eng, m.ComplaintBatchLink) == 0  # H1: matching is never done silently here


def test_scenario_complaints_and_ground_truth_not_in_database(seeded):
    eng, _ = seeded
    with Session(eng) as s:
        assert s.scalar(select(func.count()).select_from(m.Complaint).where(
            m.Complaint.source_id.like("C-S%"))) == 0
        tables = {r[0] for r in s.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    assert not [t for t in tables if "truth" in t or "expected" in t]


def test_missing_data_stays_null(seeded):
    eng, _ = seeded
    with Session(eng) as s:
        blank = s.scalar(select(func.count()).select_from(m.Complaint).where(
            m.Complaint.reported_batch_text.is_(None)))
        empty = s.scalar(select(func.count()).select_from(m.Complaint).where(
            m.Complaint.reported_batch_text == ""))
        assert blank > 0 and empty == 0
        assert s.scalar(select(func.count()).select_from(m.Complaint).where(
            m.Complaint.dq_score.isnot(None))) == 0  # no imputation or scoring at load time


def test_raw_text_kept_verbatim_with_messy_content(seeded):
    eng, _ = seeded
    with Session(eng) as s:
        texts = [c.raw_text for c in s.scalars(select(m.Complaint).limit(2000))]
    assert any(t.isupper() for t in texts)


def test_foreign_key_integrity_and_audit_chain(seeded):
    eng, _ = seeded
    with eng.connect() as c:
        assert c.execute(text("PRAGMA foreign_key_check")).fetchall() == []
    with Session(eng) as s:
        assert audit.verify_chain(s) == (True, None)
        assert s.scalar(select(func.count()).select_from(m.AuditEvent)) == 3


def test_provenance_set_on_loaded_rows(seeded):
    eng, _ = seeded
    with Session(eng) as s:
        c = s.scalars(select(m.Complaint).limit(1)).one()
        assert c.source_system == "synthetic" and c.source_id.startswith("HC-")
        assert s.get(m.ImportJob, c.import_job_id).kind == "seed:background"


def test_second_load_without_reset_is_refused_with_clear_message(seeded, synth_dir):
    eng, _ = seeded
    before = count(eng, m.Complaint)
    with pytest.raises(ValidationFailed, match="--reset"):
        seed(eng, "background", directory=synth_dir)
    assert count(eng, m.Complaint) == before


def test_reset_rebuilds_to_identical_counts(seeded, synth_dir):
    eng, first = seeded
    again = seed(eng, "all", reset=True, directory=synth_dir)
    assert again["loaded"] == first["loaded"]


def test_scenarios_require_background_first(tmp_path, synth_dir):
    eng = make_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    init_db(eng)
    with pytest.raises(ValidationFailed, match="background"):
        seed(eng, "s1", directory=synth_dir)
    eng.dispose()


def test_scenario_by_scenario_load(tmp_path, synth_dir):
    eng = make_engine(f"sqlite:///{tmp_path / 'step.db'}")
    seed(eng, "background", reset=True, directory=synth_dir)
    seed(eng, "s1", directory=synth_dir)
    seed(eng, "s2", directory=synth_dir)
    with Session(eng) as s:
        codes = {b.batch_code for b in s.scalars(select(m.Batch))}
    assert {"B401", "B402", "B205", "B206", "B310", "B290", "B380"} <= codes
    eng.dispose()
