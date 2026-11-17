"""Exact cosine nearest-neighbour search over stored embeddings (numpy, behind an interface)."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.models import Complaint


class VectorIndex:
    def __init__(self, dim: int, version: str):
        self.dim, self.version = dim, version
        self.ids: list[str] = []
        self.times: list[datetime] = []
        self.matrix = np.zeros((0, dim), dtype=np.float32)
        self._pos: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self.ids)

    @classmethod
    def from_db(cls, session: Session, dim: int, version: str) -> VectorIndex:
        idx = cls(dim, version)
        rows = session.execute(
            select(Complaint.id, Complaint.received_at, Complaint.embedding)
            .where(Complaint.embedding_model_version == version, Complaint.embedding.is_not(None))
            .order_by(Complaint.received_at)).all()
        if rows:
            idx.ids = [r[0] for r in rows]
            idx.times = [r[1] for r in rows]
            idx.matrix = np.vstack([np.frombuffer(r[2], dtype=np.float32) for r in rows])
            idx._pos = {cid: i for i, cid in enumerate(idx.ids)}
        return idx

    def add(self, cid: str, received_at: datetime, vec: np.ndarray) -> None:
        if cid in self._pos:
            self.matrix[self._pos[cid]] = vec
            return
        self._pos[cid] = len(self.ids)
        self.ids.append(cid)
        self.times.append(received_at)
        self.matrix = np.vstack([self.matrix, vec.reshape(1, -1)])

    def vector(self, cid: str) -> np.ndarray | None:
        i = self._pos.get(cid)
        return None if i is None else self.matrix[i]

    def top_k(self, vec: np.ndarray, k: int = 10, exclude: str | None = None,
              received_before: datetime | None = None,
              exclude_within: tuple[datetime, timedelta] | None = None) -> list[tuple[str, float]]:
        """Top-k (id, cosine). `received_before` keeps only complaints received at or before it;
        `exclude_within=(t, d)` drops complaints received within d of t (either side)."""
        if not len(self.ids):
            return []
        sims = self.matrix @ vec
        mask = np.ones(len(sims), dtype=bool)
        if exclude is not None and exclude in self._pos:
            mask[self._pos[exclude]] = False
        if received_before is not None:
            mask &= np.array([t <= received_before for t in self.times])
        if exclude_within is not None:
            t0, gap = exclude_within
            mask &= np.array([abs(t - t0) > gap for t in self.times])
        sims = np.where(mask, sims, -2.0)
        k = min(k, int(mask.sum()))
        if k <= 0:
            return []
        top = np.argpartition(-sims, k - 1)[:k]
        top = top[np.argsort(-sims[top])]
        return [(self.ids[i], float(sims[i])) for i in top]
