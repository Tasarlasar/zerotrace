"""Monthly complaint probability per product and category (FR-077), kept small on purpose.

Model: logistic regression on four visible features of the past (last month, last 3 months, 12-month
mean, same month a year ago). Target: "at least one complaint next month". The earliest 75 % of months
train the model and the latest 25 % test it, so no test month is used in training. The seasonal-naive
baseline says "a complaint happens if one happened in the same month last year".
The model is shown only if it beats the baseline by the TRD 11.4 margin; otherwise the result carries
the label "not better than baseline" and lists only baseline probabilities. Predictions are advisory
and never suppress an incident alert.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

import numpy as np
from sklearn.linear_model import LogisticRegression
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.analytics.pareto import primary_categories
from zerotrace.models import Complaint, Product

FEATURES = ["last_month", "last_3_months", "mean_12_months", "same_month_last_year"]
MIN_SERIES_TOTAL = 24      # series with fewer complaints in all of history are not modelled
TRAIN_SHARE = 0.75
MIN_BRIER_GAIN = 0.10      # TRD 11.4: at least 10 % better than the baseline
SLOPE_RANGE = (0.8, 1.2)   # TRD 11.4: calibration slope
BOOTSTRAPS = 40


def _month_index(dt: datetime) -> int:
    return dt.year * 12 + dt.month - 1


def _label(idx: int) -> str:
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def _series(session: Session) -> tuple[dict[tuple[str, str], dict[int, int]], int, int]:
    cats = primary_categories(session)
    pcode = {p.id: p.code for p in session.scalars(select(Product))}
    out: dict[tuple[str, str], dict[int, int]] = defaultdict(lambda: defaultdict(int))
    first, last = None, None
    for cid, at, pid in session.execute(select(Complaint.id, Complaint.received_at, Complaint.product_id)):
        m = _month_index(at)
        first = m if first is None else min(first, m)
        last = m if last is None else max(last, m)
        if pid and cid in cats:
            out[(pcode.get(pid, pid), cats[cid])][m] += 1
    if first is None:
        return {}, 0, -1
    keep = {k: v for k, v in out.items() if sum(v.values()) >= MIN_SERIES_TOTAL}
    return keep, first, last


def _features(counts: dict[int, int], t: int) -> list[float]:
    g = counts.get
    return [min(g(t - 1, 0), 3), min(sum(g(t - i, 0) for i in (1, 2, 3)), 6),
            sum(g(t - i, 0) for i in range(1, 13)) / 12.0, min(g(t - 12, 0), 3)]


def _rows(series, lo: int, hi: int):
    keys, x, y, base = [], [], [], []
    for key, counts in series.items():
        for t in range(lo, hi + 1):
            keys.append((key, t))
            x.append(_features(counts, t))
            y.append(1 if counts.get(t, 0) > 0 else 0)
            base.append(1.0 if counts.get(t - 12, 0) > 0 else 0.0)
    return keys, np.array(x, float), np.array(y, int), np.array(base, float)


def _fit(x: np.ndarray, y: np.ndarray) -> LogisticRegression | None:
    if len(set(y.tolist())) < 2:
        return None
    return LogisticRegression(C=1.0, max_iter=500).fit(x, y)


def _proba(model: LogisticRegression | None, x: np.ndarray, y_fallback: float) -> np.ndarray:
    return np.full(len(x), y_fallback) if model is None else model.predict_proba(x)[:, 1]


def _brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def _slope(p: np.ndarray, y: np.ndarray) -> float | None:
    if len(set(y.tolist())) < 2:
        return None
    z = np.log(np.clip(p, 1e-4, 1 - 1e-4) / (1 - np.clip(p, 1e-4, 1 - 1e-4))).reshape(-1, 1)
    return float(LogisticRegression(C=1e6, max_iter=500).fit(z, y).coef_[0][0])


def evaluate(session: Session, with_predictions: bool = True) -> dict:
    series, first, last = _series(session)
    n_months = last - first + 1
    # the first 12 months have no 12-month history, so rows start at first + 12
    lo = first + 12
    if not series or n_months < 12 + 24:
        return {"status": "insufficient_data", "label": "not enough history to model",
                "months_available": max(n_months, 0), "predictions": []}
    cut = lo + int((last - lo + 1) * TRAIN_SHARE) - 1      # last training month
    _k, xtr, ytr, _b = _rows(series, lo, cut)
    keys_te, xte, yte, bte = _rows(series, cut + 1, last)
    model = _fit(xtr, ytr)
    pte = _proba(model, xte, float(ytr.mean()))
    b_model, b_base = _brier(pte, yte), _brier(bte, yte)
    gain = (b_base - b_model) / b_base if b_base > 0 else 0.0
    slope = _slope(pte, yte)
    better = gain >= MIN_BRIER_GAIN and slope is not None and SLOPE_RANGE[0] <= slope <= SLOPE_RANGE[1]
    result = {
        "status": "ok",
        "label": "better than baseline" if better else "not better than baseline",
        "better_than_baseline": better,
        "split": {"train_months": [_label(lo), _label(cut)], "test_months": [_label(cut + 1), _label(last)],
                  "train_rows": int(len(ytr)), "test_rows": int(len(yte)), "series": len(series),
                  "no_leakage": True},
        "features": FEATURES,
        "metrics": {"brier_model": round(b_model, 4), "brier_seasonal_naive": round(b_base, 4),
                    "brier_gain": round(gain, 4), "required_gain": MIN_BRIER_GAIN,
                    "calibration_slope": None if slope is None else round(slope, 3),
                    "required_slope": list(SLOPE_RANGE), "test_positive_rate": round(float(yte.mean()), 4)},
        "coefficients": {} if model is None else {
            f: round(float(c), 4) for f, c in zip(FEATURES, model.coef_[0], strict=True)},
        "limits": ["One time split, not 12 rolling-origin folds (docs/DEVIATIONS.md).",
                   "Brier score of 'any complaint' replaces MASE of counts (docs/DEVIATIONS.md).",
                   "Advisory only. It never suppresses an incident alert.",
                   "Synthetic data results show the mechanics, not real-world accuracy."],
        "predictions": [],
    }
    if with_predictions:
        result["predictions"] = _predict_next(series, last, xtr, ytr, model, better)
        result["predicting_month"] = _label(last + 1)
    return result


def _predict_next(series, last: int, xtr, ytr, model, better: bool) -> list[dict]:
    t = last + 1
    keys = list(series)
    x = np.array([_features(series[k], t) for k in keys], float)
    base = [1.0 if series[k].get(t - 12, 0) > 0 else 0.0 for k in keys]
    if not better or model is None:
        rows = [{"product": k[0], "category": k[1], "baseline_probability": b, "probability": None,
                 "interval": None} for k, b in zip(keys, base, strict=True)]
        rows.sort(key=lambda r: (-r["baseline_probability"], r["product"], r["category"]))
        return rows[:20]
    p = model.predict_proba(x)[:, 1]
    rng = np.random.default_rng(0)
    boots = []
    for _ in range(BOOTSTRAPS):
        idx = rng.integers(0, len(ytr), len(ytr))
        m = _fit(xtr[idx], ytr[idx])
        if m is not None:
            boots.append(m.predict_proba(x)[:, 1])
    lo, hi = (np.percentile(boots, [10, 90], axis=0) if boots else (p, p))
    rows = [{"product": k[0], "category": k[1], "probability": round(float(pi), 3),
             "interval": [round(float(a), 3), round(float(b), 3)], "baseline_probability": bb}
            for k, pi, a, b, bb in zip(keys, p, lo, hi, base, strict=True)]
    top: dict[str, dict] = {}
    for r in sorted(rows, key=lambda r: -r["probability"]):
        top.setdefault(r["product"], r)
    for r in rows:
        r["likely_category_for_product"] = top[r["product"]]["category"] == r["category"]
    rows.sort(key=lambda r: (-r["probability"], r["product"], r["category"]))
    return rows[:20]
