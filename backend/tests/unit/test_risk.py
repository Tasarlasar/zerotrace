"""TRD 10 worked example and the uncertainty rules (FR-080, FR-081, FR-082, gate H5)."""
import pytest

from zerotrace import config
from zerotrace.risk import scoring as r

CFG = config.load_yaml("risk")
EXAMPLE = {"S": 0.85, "E": 0.55, "Rc": 0.40, "T": 0.30, "A": 0.70}


def test_worked_example_matches_trd_to_two_decimals():
    res = r.compute_risk(EXAMPLE, CFG)
    assert res.risk == 60.25 and res.band == "High"
    assert r.sort_key(res.risk, 0.6, CFG) == 66.25
    assert sum(res.contributions.values()) == pytest.approx(60.25, abs=0.02)


def test_bands_and_safety_override_with_reason():
    assert r.band_of(75, CFG["bands"]) == "Critical" and r.band_of(74.99, CFG["bands"]) == "High"
    assert r.band_of(50, CFG["bands"]) == "High" and r.band_of(25, CFG["bands"]) == "Medium"
    assert r.band_of(24.99, CFG["bands"]) == "Low"
    low = {"S": 0.15, "E": 0.0, "Rc": 0.0, "T": 0.0, "A": 0.0}
    plain, flagged = r.compute_risk(low, CFG), r.compute_risk(low, CFG, safety_flag=True)
    assert plain.band == "Low" and flagged.band == "Critical" and "safety" in flagged.override
    assert flagged.risk == plain.risk                       # only the band is forced


def test_factor_formulas():
    assert r.exposure_factor(0, 50000) == 0
    assert r.exposure_factor(10**9, 50000) == 1.0
    assert r.exposure_factor(900, 50000) == pytest.approx(0.6285, abs=1e-3)
    assert r.recurrence_factor(0) == 0 and r.recurrence_factor(3) == pytest.approx(0.6321, abs=1e-4)


def test_out_of_range_factor_is_rejected_not_clipped():
    with pytest.raises(ValueError):
        r.compute_risk({**EXAMPLE, "S": 1.2}, CFG)


def test_uncertainty_is_separate_and_never_lowers_risk():
    base = r.compute_risk(EXAMPLE, CFG)
    for terms in ({k: 0.0 for k in CFG["uncertainty_weights"]}, {k: 1.0 for k in CFG["uncertainty_weights"]}):
        u = r.compute_uncertainty(terms, CFG)
        assert r.compute_risk(EXAMPLE, CFG).risk == base.risk          # U is not an input to Risk
        assert r.sort_key(base.risk, u.value, CFG) >= base.risk        # it only adds to the sort key
    hi = r.compute_uncertainty({k: 1.0 for k in CFG["uncertainty_weights"]}, CFG)
    assert hi.value == pytest.approx(1.0) and hi.label == "High"


def test_equal_risk_different_gaps_show_different_uncertainty():
    zero = {k: 0.0 for k in CFG["uncertainty_weights"]}
    a = r.compute_uncertainty(zero, CFG)
    b = r.compute_uncertainty({**zero, "missing_batch_share": 0.5}, CFG)
    assert a.value == 0 and a.label == "Low"
    assert b.value == pytest.approx(0.175) and b.value != a.value
    assert r.sort_key(60.25, b.value, CFG) > r.sort_key(60.25, a.value, CFG)


def test_changing_weights_does_not_alter_a_stored_score(engine):
    """Stored score keeps its config version; only an explicit recompute changes it (FR-082)."""
    from sqlalchemy.orm import Session

    from zerotrace.models import Incident
    with Session(engine) as s:
        inc = Incident(title="t", risk_score=60.25, risk_config_version=1)
        s.add(inc)
        s.flush()
        new = {**CFG, "weights": {"S": 0.5, "E": 0.2, "Rc": 0.1, "T": 0.1, "A": 0.1}}
        r.compute_risk(EXAMPLE, new)                       # computing with other weights stores nothing
        s.refresh(inc)
        assert inc.risk_score == 60.25 and inc.risk_config_version == 1
