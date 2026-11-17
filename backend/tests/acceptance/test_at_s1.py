"""Scenario 1 acceptance tests AT-S1-01..06 (TRD 14.2), driven by the replay list one complaint at a time."""
import numpy as np
import pytest
from sqlalchemy import select

from zerotrace.errors import PermissionDenied
from zerotrace.models import (
    Batch,
    Complaint,
    ComplaintBatchLink,
    ComplaintLabel,
    ComplaintLink,
    Hypothesis,
    Incident,
    IncidentComplaint,
    IncidentScope,
    MaterialLot,
)
from zerotrace.nlp.pipeline import confirm_batch
from zerotrace.nlp.taxonomy import NOVEL
from zerotrace.trace import batch_candidates as bc
from zerotrace.trace import genealogy as gen
from zerotrace.trace.scope import build_scope

S1 = {"C-S1-1", "C-S1-2", "C-S1-3", "C-S1-4", "C-S1-5"}


def s1_incident_members(snapshot):
    for d in snapshot.values():
        if "C-S1-2" in d["members"]:
            return d
    return None


def test_at_s1_01_novelty_or_low_confidence_review_with_neighbours(replayed):
    s = replayed.s
    c1, c2 = (s.get(Complaint, replayed.out[x]["complaint_id"]) for x in ("C-S1-1", "C-S1-2"))
    thr = replayed.m.tax.review_threshold
    for c in (c1, c2):
        assert c.needs_review and c.review_reason
        prim = s.scalars(select(ComplaintLabel).where(ComplaintLabel.complaint_id == c.id,
                                                      ComplaintLabel.is_primary.is_(True))).one()
        assert prim.label == NOVEL or prim.confidence < thr      # never a confident wrong class
    assert c2.novelty_flag and len(c2.novelty_detail["neighbours"]) == replayed.m.novelty.k
    assert all(n["distance"] > 0 for n in c2.novelty_detail["neighbours"])
    snap = s1_incident_members(replayed.after["C-S1-2"])
    assert snap["novel"] is True                                   # incident carries the novel flag


def test_at_s1_02_correlation_timing(replayed):
    after2 = s1_incident_members(replayed.after["C-S1-2"])
    assert {"C-S1-1", "C-S1-2"} <= after2["members"]
    after3 = s1_incident_members(replayed.after["C-S1-3"])
    assert "C-S1-3" in after3["members"]
    after5 = s1_incident_members(replayed.after["C-S1-5"])
    assert S1 <= after5["members"] | after5["pending"]
    assert "C-S1-4" in after5["pending"]                          # pending batch confirmation, not a normal member
    assert replayed.out["C-S1-2"]["outcome"].action == "created"


def test_at_s1_03_link_explanation_cites_lot_supplier_time_text_with_weights(replayed):
    s = replayed.s
    a, b = replayed.cid("C-S1-1"), replayed.cid("C-S1-3")     # product X vs product Y
    x, y = sorted((a, b))
    link = s.scalars(select(ComplaintLink).where(ComplaintLink.complaint_a_id == x,
                                                 ComplaintLink.complaint_b_id == y)).one()
    t = {i["term"]: i for i in link.explanation["terms"]}
    assert "L-7701" in t["shared_material_lot"]["shared"] and t["shared_material_lot"]["weight"] == 0.30
    assert "S-07" in t["shared_supplier"]["shared"]
    assert t["time_proximity"]["hours_apart"] > 0 and t["time_proximity"]["weight"] > 0
    assert 0 <= t["text_similarity"]["cosine"] <= 1 and t["text_similarity"]["weight"] == 0.25
    assert link.kind == "incident" and link.score >= replayed.m.cfg["incident_threshold"]
    assert link.config_version is not None
    assert "L-7701" in link.explanation["summary"] and "S-07" in link.explanation["summary"]


def test_at_s1_04_negative_controls_are_not_members(replayed):
    s = replayed.s
    final = s1_incident_members(replayed.after["C-S1-5"])
    inc_id = replayed.incident_of("C-S1-2")
    in_incident = final["members"] | final["pending"]
    for nc in ("C-S1-NC1", "C-S1-NC2"):
        assert nc not in in_incident
    assert not any(x.startswith("C-S1-BG-") for x in in_incident)
    rows = s.scalars(select(IncidentComplaint).where(IncidentComplaint.incident_id == inc_id)).all()
    nc1 = [r for r in rows if s.get(Complaint, r.complaint_id).source_id == "C-S1-NC1"]
    assert all(r.membership == "watch" for r in nc1)              # watch link only
    assert all(r.link_score < replayed.m.cfg["incident_threshold"] for r in nc1)
    nc1_cid = replayed.cid("C-S1-NC1")
    assert s.scalars(select(ComplaintLink).where(
        (ComplaintLink.complaint_a_id == nc1_cid) | (ComplaintLink.complaint_b_id == nc1_cid))).first()


def test_at_s1_05_scope_forward_trace_and_impact_status(replayed):
    s = replayed.s
    lot = s.scalars(select(MaterialLot).where(MaterialLot.lot_code == "L-7701")).one()
    fwd = gen.forward_from_lot(s, lot.id)
    assert {(b["product_code"], b["batch_code"]) for b in fwd["batches"]} == {
        ("X", "B401"), ("X", "B402"), ("Y", "B205"), ("Y", "B206")}
    assert {c["customer_ref"] for c in fwd["customers"].values()} == {f"CUST-S1-{x}" for x in "ABCDE"}
    inc = replayed.incident_of("C-S1-2")
    scope = build_scope(s, inc)
    assert scope["lead_suspect_lots"] == ["L-7701"]
    rows = s.scalars(select(IncidentScope).where(IncidentScope.incident_id == inc)).all()

    def code(r):
        return r.basis.get("batch_code") or r.basis.get("customer_ref")

    def by(kind, status):
        return {code(r) for r in rows if r.entity_type == kind and r.impact_status == status}

    assert by("batch", "confirmed") == {"B401", "B402", "B205", "B206"}
    assert by("batch", "unverified") == {"B380"}
    assert by("customer", "confirmed") == {f"CUST-S1-{x}" for x in "ABCE"}
    assert by("customer", "potential") == {"CUST-S1-D"}           # D complained, batch not confirmed
    assert all(r.basis.get("basis") for r in rows)                # every row cites source records
    units = scope["units_exposed"]
    assert units["confirmed"] == 800 and units["potential"] == 150 and units["unverified"] == 100
    lots = [r for r in rows if r.entity_type == "material_lot" and r.impact_status == "potential"]
    assert [r.basis["lot_code"] for r in lots] == ["L-7701"]
    assert "not a verified cause" in lots[0].basis["note"]        # hypothesis stays apart from verified
    assert s.scalars(select(Hypothesis)).first() is None
    gap = [g for g in scope["gaps"] if g["kind"] == "batch_unconfirmed"]
    assert gap and gap[0]["complaint"] == "C-S1-4" and gap[0]["request"]["who"]


def test_at_s1_06_no_silent_choice(replayed):
    s = replayed.s
    c4 = replayed.cid("C-S1-4")
    links = bc.candidate_links(s, c4)
    codes = [s.get(Batch, lk.batch_id).batch_code for lk in links]
    assert codes == ["B402", "B380"] and links[0].score > links[1].score
    assert all(lk.status == "candidate" and lk.decided_by is None and lk.evidence["terms"] for lk in links)
    assert links[0].evidence["terms"]["incident_batch_overlap"] == 1.0
    assert not bc.firm_batch_ids(s, c4)                           # still batch-unconfirmed
    assert s.scalars(select(ComplaintBatchLink).where(ComplaintBatchLink.status == "confirmed")).first() is None
    b402 = links[0].batch_id
    with pytest.raises(PermissionDenied):                         # automated or unauthorised paths fail
        bc.confirm_batch_link(s, c4, b402, "system", "SYSTEM", "auto")
    with pytest.raises(PermissionDenied):
        bc.confirm_batch_link(s, c4, b402, "ps1", "PS", "auto")
    assert not bc.firm_batch_ids(s, c4)
    inc_id = replayed.incident_of("C-S1-2")
    assert replayed.s.scalars(select(IncidentComplaint).where(
        IncidentComplaint.complaint_id == c4, IncidentComplaint.incident_id == inc_id)).one().membership == "pending_batch"

    # a QI confirms: only now is the batch firm, membership is re-evaluated and audited
    confirm_batch(s, replayed.m, c4, b402, "qi.rao", "QI", "customer D photographed the pack: B402", replayed.builder)
    assert bc.firm_batch_ids(s, c4) == [b402]
    mem = s.scalars(select(IncidentComplaint).where(IncidentComplaint.complaint_id == c4,
                                                    IncidentComplaint.incident_id == inc_id)).one()
    assert mem.membership == "member"
    rows = s.scalars(select(IncidentScope).where(IncidentScope.incident_id == inc_id,
                                                 IncidentScope.entity_type == "customer")).all()
    assert {r.basis["customer_ref"] for r in rows if r.impact_status == "confirmed"} == {
        f"CUST-S1-{x}" for x in "ABCDE"}
    assert s.scalars(select(Incident).where(Incident.id == inc_id)).one().status == "candidate"


def test_per_complaint_latency_p95_under_5_seconds(replayed):
    assert float(np.percentile(replayed.seconds, 95)) < 5.0
