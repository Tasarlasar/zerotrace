"""Symptom-novelty signal (TRD D4 option B, FR-024).

A complaint is novel when the mean cosine distance to its k nearest *historical* neighbours
is above a percentile of the same statistic measured on history (leave-one-out). History
means complaints received more than `baseline_lag_days` before this one, so an emerging issue
is not hidden by its own first complaints. Neighbours and distances are returned as evidence.
Texts shorter than `min_words` are never flagged (garbled-text mitigation).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.models import Complaint
from zerotrace.nlp.vector_index import VectorIndex


@dataclass
class NoveltyModel:
    k: int
    percentile: float
    threshold: float
    baseline_lag_days: int
    min_words: int
    n_reference: int
    embedding_version: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _knn_mean_distance(index: VectorIndex, vec: np.ndarray, k: int, at, lag, exclude=None,
                       history_only=False):
    hits = index.top_k(vec, k=k, exclude=exclude, received_before=(at - lag) if history_only else None,
                       exclude_within=(at, lag))
    if not hits:
        return None, []
    return float(np.mean([1 - s for _, s in hits])), hits


def calibrate(index: VectorIndex, cfg: dict, sample: int = 1500, seed: int = 42) -> NoveltyModel:
    """Threshold = percentile of leave-one-out k-NN mean distance over a sample of history."""
    n = cfg["novelty"]
    lag = timedelta(days=n.get("baseline_lag_days", 30))
    rng = np.random.default_rng(seed)
    ids = np.arange(len(index))
    if len(ids) > sample:
        ids = rng.choice(ids, sample, replace=False)
    dists = []
    for i in ids:
        d, _ = _knn_mean_distance(index, index.matrix[i], n["k"], index.times[i], lag,
                                  exclude=index.ids[i])
        if d is not None:
            dists.append(d)
    if not dists:
        raise ValueError("cannot calibrate novelty: no historical embeddings")
    return NoveltyModel(n["k"], n["percentile"], float(np.percentile(dists, n["percentile"])),
                        n.get("baseline_lag_days", 30), n["min_words"], len(dists), index.version)


def assess(session: Session, model: NoveltyModel, index: VectorIndex, complaint: Complaint,
           vec: np.ndarray) -> dict:
    """Return {flag, mean_distance, threshold, neighbours:[{complaint,source_id,distance,text}]}."""
    if len(complaint.raw_text.split()) < model.min_words:
        return {"flag": False, "reason": "text too short to judge novelty", "neighbours": [],
                "threshold": model.threshold}
    lag = timedelta(days=model.baseline_lag_days)
    mean_d, hits = _knn_mean_distance(index, vec, model.k, complaint.received_at, lag,
                                      exclude=complaint.id, history_only=True)
    if mean_d is None:
        return {"flag": False, "reason": "no historical baseline", "neighbours": [],
                "threshold": model.threshold}
    rows = {c.id: c for c in session.scalars(select(Complaint).where(
        Complaint.id.in_([h[0] for h in hits])))}
    neighbours = [{"complaint_id": cid, "source_id": rows[cid].source_id,
                   "distance": round(1 - s, 4), "text": rows[cid].raw_text[:120]}
                  for cid, s in hits]
    return {"flag": mean_d > model.threshold, "mean_distance": round(mean_d, 4),
            "threshold": round(model.threshold, 4), "percentile": model.percentile,
            "k": model.k, "neighbours": neighbours}
