from datetime import datetime, timedelta

import numpy as np
import pytest

from zerotrace.correlation.scorer import KINDS, Profile, load_cfg, score_pair

T0 = datetime(2025, 6, 2, 8, 0)
CFG = load_cfg()


def firm(lots=("L-1",), sup=("S-1",), run="R-1", line="L1", batch="B1"):
    s = {k: {} for k in KINDS}
    s["batch"] = {f"id-{batch}": batch}
    s["lot"] = {f"id-{x}": x for x in lots}
    s["supplier"] = {f"id-{x}": x for x in sup}
    s["run"] = {f"id-{run}": run}
    s["line"] = {f"id-{line}": line}
    return s


def prof(cid, hours=0, vec=None, category="contamination", family="Dry mixes", sets=None, cand=None):
    return Profile(cid, cid, T0 + timedelta(hours=hours), "p", family, category, vec,
                   firm=sets or {}, cand=cand or [], has_firm=sets is not None)


def terms(res):
    return {t["term"]: t for t in res["terms"]}


def test_shared_lot_and_supplier_are_itemised_with_weights():
    v = np.array([1.0, 0.0], dtype=np.float32)
    a = prof("a", 0, v, sets=firm(lots=("L-7701", "L-2"), sup=("S-07", "S-05"), batch="B401", run="R1"))
    b = prof("b", 31, v, sets=firm(lots=("L-7701",), sup=("S-07",), batch="B205", run="R2", line="L2"))
    r = score_pair(a, b, CFG)
    t = terms(r)
    assert t["shared_material_lot"]["shared"] == ["L-7701"] and t["shared_material_lot"]["weight"] == 0.30
    assert t["shared_supplier"]["shared"] == ["S-07"]
    assert t["shared_batch"]["value"] == 0 and t["shared_run"]["value"] == 0
    assert t["text_similarity"]["cosine"] == 1.0 and t["time_proximity"]["hours_apart"] == 31.0
    assert r["score"] == pytest.approx(sum(x["contribution"] for x in r["terms"]), abs=1e-3)
    assert "L-7701" in r["summary"] and "S-07" in r["summary"] and "31.0 h apart" in r["summary"]
    assert r["uses_unconfirmed_candidates"] is False


def test_score_is_clipped_to_unit_interval_and_symmetric():
    v = np.array([1.0, 0.0], dtype=np.float32)
    a = prof("a", 0, v, sets=firm())
    b = prof("b", 1, v, sets=firm())
    r = score_pair(a, b, CFG)
    assert r["score"] == 1.0
    assert score_pair(b, a, CFG)["score"] == r["score"]


def test_mismatched_firm_identifiers_are_penalised():
    v = np.array([1.0, 0.0], dtype=np.float32)
    a = prof("a", 0, v, sets=firm(lots=("L-1",), sup=("S-5",), batch="B1", run="R1", line="L1"))
    b = prof("b", 24, v, sets=firm(lots=("L-9",), sup=("S-5",), batch="B2", run="R2", line="L2"))
    t = terms(score_pair(a, b, CFG))
    assert t["identifier_mismatch"]["value"] == 1.0 and t["identifier_mismatch"]["contribution"] < 0


def test_no_identifiers_degrades_to_text_and_time_only():
    v = np.array([1.0, 0.0], dtype=np.float32)
    a, b = prof("a", 0, v), prof("b", 2, v)
    r = score_pair(a, b, CFG)
    t = terms(r)
    assert all(t[k]["value"] == 0 for k in ("shared_batch", "shared_material_lot", "shared_run"))
    assert 0 < r["score"] < CFG["incident_threshold"] + 0.05


def test_candidate_evidence_is_flagged_and_discounted():
    v = np.array([1.0, 0.0], dtype=np.float32)
    anchor = prof("a", 0, v, sets=firm(batch="B402"))
    cand_sets = firm(batch="B402")
    pend = prof("p", 5, v, cand=[(0.7, cand_sets), (0.3, firm(lots=("L-X",), sup=("S-X",), batch="B380",
                                                                   run="R-X", line="L9"))])
    r = score_pair(pend, anchor, CFG)
    t = terms(r)
    assert r["uses_unconfirmed_candidates"] is True
    assert t["shared_material_lot"]["from_unconfirmed_candidates"] is True
    assert t["shared_batch"]["value"] == pytest.approx(0.7 * CFG["candidate_evidence_factor"], abs=1e-3)
    assert "unconfirmed candidate" in r["summary"]
    # a pending complaint never reaches the firm-vs-firm value for the same evidence
    full = score_pair(prof("q", 5, v, sets=firm(batch="B402")), anchor, CFG)
    assert r["score"] < full["score"]


def test_two_pending_complaints_have_no_identifier_evidence():
    v = np.array([1.0, 0.0], dtype=np.float32)
    p1 = prof("p1", 0, v, cand=[(1.0, firm())])
    p2 = prof("p2", 1, v, cand=[(1.0, firm())])
    assert terms(score_pair(p1, p2, CFG))["shared_batch"]["value"] == 0


def test_lot_specificity_scales_the_lot_term_and_is_shown():
    from zerotrace.correlation.scorer import _idf
    assert _idf(1, 6000) == 1.0 and _idf(6000, 6000) == 0.0
    assert _idf(4, 6000) > _idf(62, 6000)                        # a common lot counts less
    a = prof("a", 0, sets=firm(lots=("L-COMMON",), batch="B1", run="R1"))
    b = prof("b", 1, sets=firm(lots=("L-COMMON",), batch="B2", run="R2", line="L2"))
    a.spec = b.spec = {"id-L-COMMON": 0.4}
    t = terms(score_pair(a, b, CFG))["shared_material_lot"]
    assert t["value"] == 0.4 and t["contribution"] == pytest.approx(0.12)
    assert t["specificity"] == {"L-COMMON": 0.4}
    assert "L-COMMON (specificity 0.40)" in score_pair(a, b, CFG)["summary"]
