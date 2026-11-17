"""One test per policy rule (FR-051) plus invalid-file handling (TRD 9.6)."""
import shutil

import pytest
import yaml
from sqlalchemy.orm import Session

from zerotrace import config
from zerotrace.errors import ConfigInvalid
from zerotrace.models import Alert
from zerotrace.resolution import policy as pol

POLICY = pol.Policy(config.load_yaml("policy"), 1)
BASE = {"safety_flag": False, "incident_open": True, "batch_impact": "confirmed", "value": 20.0,
        "qty": 1, "claims_90d": 1, "value_mismatch": False, "incident_in_scope": True,
        "customer_complained": True, "cause_verified": False, "update_due": False}


def d(**kw):
    return pol.decide(POLICY, {**BASE, **kw})


def test_r001_safety_is_tier_s_and_beats_every_other_rule():
    x = d(safety_flag=True)
    assert (x.rule_id, x.tier) == ("R-001", "S")
    assert x.outcome["block_drafts"] and x.outcome["urgent_task"]


def test_r010_confirmed_impact_within_cap_is_tier_1_no_proof():
    x = d()
    assert (x.rule_id, x.tier) == ("R-010", "1") and x.outcome["proof_required"] is False


@pytest.mark.parametrize("impact", ["potential", "unverified"])
def test_r011_potential_or_unverified_is_tier_1_without_asserting_cause(impact):
    x = d(batch_impact=impact)
    assert (x.rule_id, x.tier) == ("R-011", "1") and x.outcome["wording"] == "no_cause"


def test_r020_value_in_tier_2_range_or_quantity_above_two():
    assert (d(value=500.0).rule_id, d(value=500.0).tier) == ("R-020", "2")
    assert (d(qty=3, value=30.0).rule_id, d(qty=3, value=30.0).tier) == ("R-020", "2")
    assert d(value=100.0, qty=2).tier == "1"                       # exactly at the caps stays tier 1


def test_r021_above_tier_2_cap_is_tier_3():
    assert (d(value=1000.01).rule_id, d(value=1000.01).tier) == ("R-021", "3")


def test_r030_repeat_claimant_flag_does_not_change_the_tier():
    x = d(claims_90d=3)
    assert x.tier == "1" and [f["flag"] for f in x.flags] == ["repeat_claimant"]
    assert d(claims_90d=2).flags == []


def test_r031_value_mismatch_flag_does_not_change_the_tier():
    x = d(value_mismatch=True, claims_90d=4)
    assert x.tier == "1" and {f["flag"] for f in x.flags} == {"value_mismatch", "repeat_claimant"}
    assert all(f["rule_id"] for f in x.flags)


def test_no_rule_matches_gives_tier_0_and_manual_review():
    x = d(incident_open=False, batch_impact="none")
    assert (x.rule_id, x.tier, x.matched) == (None, "0", False)
    y = d(value=None)                                             # unknown value is never guessed
    assert y.tier == "0" and not y.matched


def test_event_rules_r040_r050_r060():
    f = {**BASE, "customer_complained": False}
    assert pol.event_rule(POLICY, "R-040", f)["draft"] == "proactive_outreach"
    assert pol.event_rule(POLICY, "R-040", BASE) is None            # already complained
    assert pol.event_rule(POLICY, "R-050", {**BASE, "update_due": True})["draft"] == "interim_update"
    assert pol.event_rule(POLICY, "R-050", {**BASE, "update_due": True, "cause_verified": True}) is None
    assert pol.event_rule(POLICY, "R-060", {**BASE, "cause_verified": True})["draft"] == "closure"
    assert pol.event_rule(POLICY, "R-060", BASE) is None


def test_invalid_policy_file_is_refused_and_last_valid_stays(engine, tmp_path):
    d1 = tmp_path / "cfg"
    shutil.copytree(config.CONFIG_DIR, d1)
    with Session(engine) as s:
        good = pol.load_policy(s, d1)
        assert not good.fallback and good.version == 1
        bad = yaml.safe_load((d1 / "policy.yaml").read_text())
        bad["rules"]["R-010"]["when"] = {"fact": "no_such_fact"}
        (d1 / "policy.yaml").write_text(yaml.safe_dump(bad))
        again = pol.load_policy(s, d1)
        assert again.fallback and again.version == 1 and "unknown facts" in again.error
        assert again.data["rules"]["R-010"]["when"] != {"fact": "no_such_fact"}
        assert s.query(Alert).filter_by(kind="policy_invalid", target_role="DA").count() == 1
        pol.load_policy(s, d1)                                       # same error again: no second alert
        assert s.query(Alert).filter_by(kind="policy_invalid").count() == 1


def test_invalid_structure_variants_raise():
    for mutate in (lambda p: p["rules"]["R-001"].update(kind="nope"),
                   lambda p: p["rules"]["R-010"]["outcome"].update(tier="9"),
                   lambda p: p["tiers"]["1"].pop("cap_units"),
                   lambda p: p["rules"]["R-030"]["outcome"].clear()):
        data = yaml.safe_load(yaml.safe_dump(config.load_yaml("policy")))
        mutate(data)
        with pytest.raises(ConfigInvalid):
            pol.validate_policy(data)
