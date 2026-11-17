"""Pairwise additive correlation scorer (TRD D3, FR-020, FR-021).

score(a, b) = clip(sum(weight_i * value_i), 0, 1) over terms from config/correlation.yaml.
Every term is returned with its raw value, weight and contribution so each link can be
explained. Identifier terms are computed from firm batches only (a batch the customer stated
exactly, or a human confirmed). A complaint with no firm batch contributes its unconfirmed
candidate batches instead, weighted by candidate probability and cut by
`candidate_evidence_factor`, and the link is flagged `uses_unconfirmed_candidates`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import config
from zerotrace.models import Batch, Complaint, ComplaintLabel, ConfigVersion, Product
from zerotrace.nlp.taxonomy import NOVEL
from zerotrace.nlp.vector_index import VectorIndex
from zerotrace.trace import batch_candidates as bc
from zerotrace.trace.genealogy import upstream_profile

KINDS = ("batch", "lot", "supplier", "run", "line")
TERM_FOR_KIND = {"batch": "shared_batch", "lot": "shared_material_lot",
                 "supplier": "shared_supplier", "run": "shared_run", "line": "shared_line"}


def load_cfg(session: Session | None = None, directory=None) -> dict:
    data = dict(config.load_yaml("correlation", directory))
    if session is not None:
        config.register_config(session, "correlation", directory, reason="correlation run")
        last = session.scalars(select(ConfigVersion).where(ConfigVersion.name == "correlation")
                               .order_by(ConfigVersion.version.desc())).first()
        data["_version"] = last.version if last else None
    return data


@dataclass
class Profile:
    id: str
    source_id: str | None
    received_at: datetime
    product_id: str | None
    family: str | None
    category: str | None
    vec: np.ndarray | None
    firm: dict[str, dict[str, str]] = field(default_factory=dict)       # kind -> {id: code}
    cand: list[tuple[float, dict[str, dict[str, str]]]] = field(default_factory=list)  # (p, sets)
    has_firm: bool = False
    spec: dict[str, float] = field(default_factory=dict)   # entity id -> specificity factor in (0, 1]


class ProfileBuilder:
    def __init__(self, session: Session, index: VectorIndex | None, taxonomy):
        self.s, self.index, self.tax = session, index, taxonomy
        self._upstream: dict[str, dict] = {}
        self._family: dict[str, str | None] = {}
        self._cache: dict[str, Profile] = {}
        self._codes: dict[str, str] = {}
        self._lot_spec: dict[str, float] | None = None
        self._lot_n: dict[str, int] = {}
        self._spec_cache: dict[str, float] = {}
    def lot_specificity(self) -> dict[str, float]:
        """IDF-style factor per material lot: log(N / n) / log(N), N = all batches, n = batches
        the lot feeds. A lot in one batch scores 1.0; a lot in every batch scores 0."""
        if self._lot_spec is None:
            from sqlalchemy import func

            from zerotrace.models import RunMaterial
            total = self.s.scalar(select(func.count(Batch.id))) or 0
            rows = self.s.execute(
                select(RunMaterial.material_lot_id, func.count(func.distinct(Batch.id)))
                .join(Batch, Batch.production_run_id == RunMaterial.production_run_id)
                .group_by(RunMaterial.material_lot_id)).all()
            self._lot_spec = {lid: _idf(n, total) for lid, n in rows}
            self._lot_n = {lid: n for lid, n in rows}
        return self._lot_spec

    def invalidate(self, complaint_id: str) -> None:
        self._cache.pop(complaint_id, None)

    def _batch_code(self, bid: str) -> str:
        if bid not in self._codes:
            b = self.s.get(Batch, bid)
            self._codes[bid] = f"{b.batch_code}" if b else bid
        return self._codes[bid]

    def _sets_for(self, batch_ids: list[str]) -> dict[str, dict[str, str]]:
        sets: dict[str, dict[str, str]] = {k: {} for k in KINDS}
        for bid in batch_ids:
            up = self._upstream.get(bid)
            if up is None:
                up = self._upstream[bid] = upstream_profile(self.s, bid)
            sets["batch"][bid] = self._batch_code(bid)
            sets["lot"].update(up["lots"])
            spec = self.lot_specificity()
            self._spec_cache.update({lid: spec.get(lid, 1.0) for lid in up["lots"]})
            sets["supplier"].update(up["suppliers"])
            if up["run"]:
                sets["run"][up["run"][0]] = up["run"][1]
            if up["line"]:
                sets["line"][up["line"][0]] = up["line"][1]
        return sets

    def _category(self, c: Complaint) -> str | None:
        labels = self.s.scalars(select(ComplaintLabel).where(ComplaintLabel.complaint_id == c.id)).all()
        model = [x for x in labels if x.source == "model" and x.label != NOVEL]
        if model:
            return max(model, key=lambda x: x.confidence or 0).label
        hist = [x for x in labels if x.source == "historical"]
        return self.tax.map_legacy(hist[0].label) if hist else None

    def build(self, c: Complaint) -> Profile:
        if c.id in self._cache:
            return self._cache[c.id]
        fam = self._family.get(c.product_id)
        if c.product_id and c.product_id not in self._family:
            p = self.s.get(Product, c.product_id)
            fam = self._family[c.product_id] = p.family if p else None
        firm_ids = bc.firm_batch_ids(self.s, c.id)
        prof = Profile(c.id, c.source_id, c.received_at, c.product_id, fam, self._category(c),
                       self.index.vector(c.id) if self.index else None)
        if firm_ids:
            prof.has_firm = True
            prof.firm = self._sets_for(firm_ids)
        else:
            links = bc.candidate_links(self.s, c.id)
            for bid, p in bc.candidate_probabilities(links).items():
                prof.cand.append((p, self._sets_for([bid])))
        prof.spec = {lid: self._spec_cache[lid] for kinds in [prof.firm] + [c for _, c in prof.cand]
                     for lid in kinds.get("lot", {}) if lid in self._spec_cache}
        self._cache[c.id] = prof
        return prof


def _idf(n: int, total: int) -> float:
    if total <= 1 or n <= 0:
        return 1.0
    return round(max(0.0, math.log(total / n) / math.log(total)), 4)
def _spec(a: Profile, b: Profile, kind: str, ids: set[str]) -> tuple[float, dict[str, float]]:
    """Best specificity among the shared entities (only lots carry a factor; a batch, run or
    line is a single unit and counts 1.0). Returns (factor, {code: factor})."""
    if kind != "lot" or not ids:
        return 1.0, {}
    per = {i: a.spec.get(i, b.spec.get(i, 1.0)) for i in ids}
    return max(per.values()), per
def _overlap(a: Profile, b: Profile, kind: str, factor: float) -> tuple[float, list[str], bool, dict]:
    """Value in [0,1], shared codes, whether unconfirmed candidates were used, specificity."""
    if a.has_firm and b.has_firm:
        shared = set(a.firm[kind]) & set(b.firm[kind])
        sp, per = _spec(a, b, kind, shared)
        return ((sp if shared else 0.0), sorted(a.firm[kind][i] for i in shared), False,
                {a.firm[kind][i]: f for i, f in per.items()})
    if a.has_firm == b.has_firm:     # both lack firm batches: no identifier evidence
        return 0.0, [], False, {}
    firm, pend = (a, b) if a.has_firm else (b, a)
    value, codes, specs = 0.0, set(), {}
    for p, sets in pend.cand:
        shared = set(sets[kind]) & set(firm.firm[kind])
        if shared:
            sp, per = _spec(a, b, kind, shared)
            value += p * sp
            codes |= {sets[kind][i] for i in shared}
            specs.update({sets[kind][i]: f for i, f in per.items()})
    value = min(value, 1.0) * factor
    return value, sorted(codes), value > 0, specs


def score_pair(a: Profile, b: Profile, cfg: dict) -> dict:
    w = cfg["weights"]
    terms, used_cand = [], False
    for kind in KINDS:
        name = TERM_FOR_KIND[kind]
        val, codes, cand, specs = _overlap(a, b, kind, cfg["candidate_evidence_factor"])
        used_cand |= cand
        term = {"term": name, "value": round(val, 4), "weight": w[name],
                "contribution": round(val * w[name], 4), "shared": codes,
                "from_unconfirmed_candidates": cand}
        if specs:
            term["specificity"] = specs
        terms.append(term)
    if a.has_firm and b.has_firm:
        none_shared = all(t["value"] == 0 for t in terms if t["term"] != "shared_supplier")
        mism = 1.0 if none_shared else 0.0
    else:
        mism = 0.0
    terms.append({"term": "identifier_mismatch", "value": mism, "weight": w["identifier_mismatch"],
                  "contribution": round(mism * w["identifier_mismatch"], 4),
                  "note": "both have firm batches and share no batch, lot, run or line"})
    hours = abs((a.received_at - b.received_at).total_seconds()) / 3600
    tval = math.exp(-math.log(2) * (hours / 24) / cfg["half_life_days"])
    cos = 0.0
    if a.vec is not None and b.vec is not None:
        cos = max(0.0, float(a.vec @ b.vec))
    cat = 1.0 if a.category and a.category == b.category else 0.0
    fam = 1.0 if a.family and a.family == b.family else 0.0
    for name, val, raw in (
        ("time_proximity", tval, {"hours_apart": round(hours, 1)}),
        ("text_similarity", cos, {"cosine": round(cos, 3)}),
        ("same_category", cat, {"category": a.category if cat else None}),
        ("same_product_family", fam, {"family": a.family if fam else None}),
    ):
        terms.append({"term": name, "value": round(val, 4), "weight": w[name],
                      "contribution": round(val * w[name], 4), **raw})
    total = min(1.0, max(0.0, sum(t["value"] * t["weight"] for t in terms)))
    return {"score": round(total, 4), "terms": terms, "uses_unconfirmed_candidates": used_cand,
            "complaint_a": a.source_id, "complaint_b": b.source_id,
            "summary": summarise(terms, a, b)}


def summarise(terms: list[dict], a: Profile, b: Profile) -> str:
    parts = []
    for t in terms:
        if t["contribution"] == 0:
            continue
        if t.get("shared"):
            tail = " (unconfirmed candidate)" if t.get("from_unconfirmed_candidates") else ""
            sp = t.get("specificity") or {}
            codes = ", ".join(f"{c} (specificity {sp[c]:.2f})" if c in sp else c for c in t["shared"])
            parts.append(f"{t['term']} {codes}{tail} +{t['contribution']:.3f}")
        elif t["term"] == "time_proximity":
            parts.append(f"{t['hours_apart']} h apart +{t['contribution']:.3f}")
        elif t["term"] == "text_similarity":
            parts.append(f"cosine {t['cosine']} +{t['contribution']:.3f}")
        else:
            parts.append(f"{t['term']} +{t['contribution']:.3f}")
    return "; ".join(parts)
