import shutil

import pytest
from sqlalchemy.orm import Session

from zerotrace import config
from zerotrace.errors import ConfigInvalid
from zerotrace.models import ConfigVersion


def test_shipped_configs_load():
    for name in config.CONFIG_NAMES:
        assert config.load_yaml(name)


def test_risk_weights_sum_to_one_and_bands_ordered():
    r = config.load_yaml("risk")
    assert abs(sum(r["weights"].values()) - 1.0) < 1e-9
    assert abs(sum(r["uncertainty_weights"].values()) - 1.0) < 1e-9
    assert r["bands"]["critical"] > r["bands"]["high"] > r["bands"]["medium"]


def test_taxonomy_has_nine_categories_plus_novel_with_five_examples_each():
    cats = config.load_yaml("taxonomy")["categories"]
    assert len(cats) == 10 and "unclassified_novel" in cats
    for name, c in cats.items():
        assert c["definition"], name
        assert len(c["examples"]) >= 5, name


def test_policy_has_rules_r001_to_r060():
    rules = config.load_yaml("policy")["rules"]
    assert {"R-001", "R-010", "R-040", "R-060"} <= set(rules)


def test_version_rows_only_when_content_changes_and_invalid_keeps_last(engine, tmp_path):
    d = tmp_path / "cfg"
    shutil.copytree(config.CONFIG_DIR, d)
    with Session(engine) as s:
        config.register_config(s, "risk", d)
        config.register_config(s, "risk", d)
        s.commit()
        assert s.query(ConfigVersion).filter_by(name="risk").count() == 1
        (d / "risk.yaml").write_text((d / "risk.yaml").read_text() + "\nextra: 1\n")
        config.register_config(s, "risk", d, created_by="qm1", reason="test")
        s.commit()
        assert s.query(ConfigVersion).filter_by(name="risk").count() == 2
        (d / "risk.yaml").write_text("weights: [unclosed")
        with pytest.raises(ConfigInvalid):
            config.register_config(s, "risk", d)
        assert s.query(ConfigVersion).filter_by(name="risk").count() == 2


def test_missing_required_key_is_invalid(tmp_path):
    (tmp_path / "risk.yaml").write_text("weights: {S: 1}\n")
    with pytest.raises(ConfigInvalid, match="missing keys"):
        config.load_yaml("risk", tmp_path)
