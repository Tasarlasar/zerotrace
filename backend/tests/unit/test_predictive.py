"""Predictive model: time split without leakage, honest label against the baseline (FR-077)."""
from datetime import datetime

import numpy as np
from sqlalchemy.orm import Session

from zerotrace.analytics import predictive
from zerotrace.models import Complaint, ComplaintLabel, Product


def _load(engine, monthly):
    """monthly(series_key, month_index) -> number of complaints; 8 years of months, 2 products."""
    with Session(engine) as s:
        prods = {c: Product(code=c, name=c) for c in ("A", "B")}
        s.add_all(prods.values())
        s.flush()
        n = 0
        for code, p in prods.items():
            for m in range(96):
                for _ in range(monthly(code, m)):
                    n += 1
                    c = Complaint(source_id=f"c{n}", received_at=datetime(2015 + m // 12, m % 12 + 1, 10),
                                  raw_text="x", product_id=p.id)
                    s.add(c)
                    s.flush()
                    s.add(ComplaintLabel(complaint_id=c.id, taxonomy_version="v1", label="packaging", is_primary=True, source="human",
                                         confidence=1.0))
        s.commit()


def test_split_has_no_leakage_and_label_follows_the_numbers(engine):
    rng = np.random.default_rng(1)
    _load(engine, lambda code, m: int(rng.poisson(0.9)))
    with Session(engine) as s:
        r = predictive.evaluate(s)
    assert r["status"] == "ok"
    train_end, test_start = r["split"]["train_months"][1], r["split"]["test_months"][0]
    assert train_end < test_start                                     # all test months after all train months
    m = r["metrics"]
    better = m["brier_gain"] >= 0.10 and m["calibration_slope"] is not None and 0.8 <= m["calibration_slope"] <= 1.2
    assert r["better_than_baseline"] == better
    assert r["label"] == ("better than baseline" if better else "not better than baseline")
    if not better:
        assert all(p["probability"] is None for p in r["predictions"])   # baseline only, no spin


def test_too_little_history_is_reported_not_modelled(engine):
    _load(engine, lambda code, m: 1 if m < 10 else 0)
    with Session(engine) as s:
        r = predictive.evaluate(s)
    assert r["status"] == "insufficient_data" and r["predictions"] == []
