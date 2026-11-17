import re
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.models import (
    AuditEvent,
    Batch,
    Complaint,
    ComplaintBatchLink,
    Customer,
    MaterialLot,
    Product,
)
from zerotrace.nlp.pipeline import ingest_and_process
from zerotrace.trace import batch_candidates as bc
from zerotrace.trace import genealogy as gen
from zerotrace.trace.serials import suspect_range

SRC = Path(__file__).resolve().parents[2] / "src" / "zerotrace"


def batch(s, product, code):
    p = s.scalars(select(Product).where(Product.code == product)).one()
    return s.scalars(select(Batch).where(Batch.product_id == p.id, Batch.batch_code == code)).one()


def test_backward_genealogy_from_b401(env):
    s, _, _ = env
    g = gen.backward(s, batch(s, "X", "B401").id)
    assert g["line"]["code"] == "L1" and g["run"]["ref"] == "R-L1-0912"
    assert "L-7701" in {x["code"] for x in g["lots"]}
    assert "S-07" in {x["code"] for x in g["suppliers"]}
    assert all(x["basis"] for x in g["lots"]) and g["run"]["basis"]


def test_forward_from_lot_returns_exactly_the_scenario_batches_and_customers(env):
    s, _, _ = env
    lot = s.scalars(select(MaterialLot).where(MaterialLot.lot_code == "L-7701")).one()
    f = gen.forward_from_lot(s, lot.id)
    assert {(b["product_code"], b["batch_code"]) for b in f["batches"]} == {
        ("X", "B401"), ("X", "B402"), ("Y", "B205"), ("Y", "B206")}
    assert {c["customer_ref"] for c in f["customers"].values()} == {
        f"CUST-S1-{x}" for x in "ABCDE"}
    assert all(d["basis"] for d in f["deliveries"])
    assert "B380" not in {b["batch_code"] for b in f["batches"]}


def test_candidates_are_ranked_with_evidence_and_never_selected(env):
    s, m, _ = env
    out = ingest_and_process(s, {
        "source_id": "T-CAND", "received_at": "2025-06-03 14:45:00", "customer_ref": "CUST-S1-D",
        "product_ref": "X", "batch_text": "", "text": "Product appears cloudy"}, m)
    c = s.get(Complaint, out["complaint_id"])
    links = bc.candidate_links(s, c.id)
    assert [s.get(Batch, lk.batch_id).batch_code for lk in links] == ["B402", "B380"]
    for lk in links:
        assert lk.status == "candidate" and lk.decided_by is None
        assert lk.method == "delivery_match" and lk.score is not None
        assert lk.alternatives and lk.evidence["basis"] and lk.evidence["auto_selected"] is False
    assert not bc.firm_batch_ids(s, c.id)


def test_empty_candidate_set_reports_gap(env):
    s, m, _ = env
    out = ingest_and_process(s, {
        "source_id": "T-NOCAND", "received_at": "2025-06-03 14:45:00", "customer_ref": "CUST-S1-E",
        "product_ref": "X", "batch_text": "", "text": "Powder is lumpy"}, m)
    assert bc.candidate_links(s, out["complaint_id"]) == []   # E never received product X


def test_reported_batch_is_resolved_only_within_the_complaints_product(env):
    s, m, _ = env
    # B205 exists for product Y only; a product X complaint citing it must not resolve
    out = ingest_and_process(s, {
        "source_id": "T-XPROD", "received_at": "2025-06-03 10:00:00", "customer_ref": "CUST-S1-A",
        "product_ref": "X", "batch_text": "B205", "text": "Particles after mixing the powder"}, m)
    assert "did not match" in out["reported_batch_note"]
    assert not bc.firm_batch_ids(s, out["complaint_id"])


def test_only_a_human_in_an_allowed_role_can_confirm(env):
    s, m, _ = env
    out = ingest_and_process(s, {
        "source_id": "T-CONF", "received_at": "2025-06-03 14:45:00", "customer_ref": "CUST-S1-D",
        "product_ref": "X", "batch_text": "", "text": "Product appears cloudy"}, m)
    cid = out["complaint_id"]
    b402 = batch(s, "X", "B402")
    for role in ("PS", "EXEC", "DA"):
        with pytest.raises(PermissionDenied):
            bc.confirm_batch_link(s, cid, b402.id, "someone", role, "because")
    with pytest.raises(ValidationFailed):
        bc.confirm_batch_link(s, cid, b402.id, "qi1", "QI", "  ")
    with pytest.raises(ValidationFailed):
        bc.confirm_batch_link(s, cid, batch(s, "X", "B395").id, "qi1", "QI", "not a candidate")
    assert not bc.firm_batch_ids(s, cid)
    link = bc.confirm_batch_link(s, cid, b402.id, "qi1", "QI", "customer read the code off the pack")
    assert link.status == "confirmed" and link.decided_by == "qi1" and link.decided_at
    other = [lk for lk in s.scalars(select(ComplaintBatchLink).where(ComplaintBatchLink.complaint_id == cid))
             if lk.batch_id != b402.id]
    assert other and all(lk.status == "rejected" for lk in other)
    ev = [e for e in s.scalars(select(AuditEvent)) if e.action == "batch_link.confirm"]
    assert ev and ev[-1].actor == "qi1" and ev[-1].after["reason"]


def test_database_refuses_a_confirmed_link_without_a_decider(env):
    s, _, _ = env
    c = s.scalars(select(Complaint)).first()
    b = s.scalars(select(Batch)).first()
    s.add(ComplaintBatchLink(complaint_id=c.id, batch_id=b.id, status="confirmed", method="x"))
    with pytest.raises(IntegrityError):
        s.flush()
    s.rollback()


def test_no_automated_code_path_writes_confirmed_status():
    """H1: outside confirm_batch_link nothing in src assigns link status 'confirmed'."""
    pat = re.compile(r"""(status\s*=\s*["']confirmed["']|\.status\s*,.*=\s*\(?\s*["']confirmed["'])""")
    hits = [str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
            if p.name != "batch_candidates.py" and "ComplaintBatchLink" in p.read_text()
            and pat.search(p.read_text())]
    assert hits == []


def test_pipeline_never_creates_confirmed_links(env):
    s, m, synth = env
    from tests.conftest import replay_rows
    for r in replay_rows(synth, "s1") + replay_rows(synth, "s2"):
        ingest_and_process(s, r, m, source_system="replay")
    assert s.scalars(select(ComplaintBatchLink).where(ComplaintBatchLink.status == "confirmed")).first() is None
    assert s.scalars(select(ComplaintBatchLink).where(ComplaintBatchLink.decided_by.is_not(None))).first() is None


def test_suspect_serial_range_uses_only_reported_serials(env):
    s, m, synth = env
    from tests.conftest import replay_rows
    for r in replay_rows(synth, "s2"):
        ingest_and_process(s, r, m, source_system="replay")
    b310 = batch(s, "Z", "B310")
    cs = [c for c in s.scalars(select(Complaint)) if c.source_id in ("C-S2-1", "C-S2-2", "C-S2-3", "C-S2-4")]
    sr = suspect_range(s, b310.id, cs)
    assert (sr["from"], sr["to"]) == (4412, 4701) and sr["batch_range"] == [4000, 4999]
    assert sr["complaint_refs"] == ["C-S2-1", "C-S2-2", "C-S2-3"]      # C-S2-4 gave no serial
    assert suspect_range(s, b310.id, [c for c in cs if c.source_id == "C-S2-4"]) is None
    assert s.scalars(select(Customer)).first()


def test_trace_queries_p95_under_two_seconds(env):
    import time

    import numpy as np
    s, _, _ = env
    ids = [b.id for b in s.scalars(select(Batch).limit(60))]
    lots = [x.id for x in s.scalars(select(MaterialLot).limit(30))]
    times = []
    for b in ids:
        t = time.perf_counter()
        gen.backward(s, b)
        times.append(time.perf_counter() - t)
    for lot in lots:
        t = time.perf_counter()
        gen.forward_from_lot(s, lot)
        times.append(time.perf_counter() - t)
    assert float(np.percentile(times, 95)) < 2.0


def test_export_filters_columns_by_role_and_keeps_statuses_apart(env):
    from tests.conftest import replay_rows
    from zerotrace.correlation.incidents import memberships
    from zerotrace.trace.exports import export_affected_csv
    from zerotrace.trace.scope import build_scope
    s, m, synth = env
    for r in replay_rows(synth, "s1"):
        ingest_and_process(s, r, m, source_system="replay")
    cid = s.scalars(select(Complaint).where(Complaint.source_id == "C-S1-2")).one().id
    inc = memberships(s, cid)[0].incident_id
    build_scope(s, inc)
    qm_csv, qm_counts = export_affected_csv(s, inc, "QM")
    exec_csv, exec_counts = export_affected_csv(s, inc, "EXEC")
    assert qm_csv.splitlines()[0].startswith("customer_ref,delivery_ref")
    assert "customer_ref" not in exec_csv.splitlines()[0] and "CUST-S1" not in exec_csv
    assert qm_counts["units"] == exec_counts["units"]
    assert qm_counts["units"]["confirmed"] == 800 and qm_counts["units"]["potential"] == 150
    assert qm_counts["units"]["unverified"] == 100
