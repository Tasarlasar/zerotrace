"""Customer and product entity resolution (TRD 5.3).

1. Deterministic first: exact source id / code, then normalised key, then a confirmed alias.
2. Fuzzy names: token similarity >= 0.92 proposes a match; >= 0.98 is applied as a reversible
   'auto' alias; between the two it stays a 'proposed' alias that needs a data admin.
3. A fuzzy match with a close runner-up is ambiguous: nothing is chosen, alternatives are kept.
Every automated match stores method, score and the alternatives considered.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.errors import ValidationFailed
from zerotrace.ingestion.normalise import normalise_product_ref
from zerotrace.models import Customer, EntityAlias, Product

PROPOSE_AT = 0.92
AUTO_AT = 0.98
AMBIGUITY_GAP = 0.02


def _norm_text(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", raw.casefold()).strip()


@dataclass
class Match:
    entity_id: str | None
    method: str            # exact | normalised | alias | fuzzy_auto | fuzzy_proposed | ambiguous | none
    score: float | None = None
    alternatives: list[dict] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        return self.entity_id is not None


class EntityResolver:
    def __init__(self, session: Session, entity_type: str):
        if entity_type not in ("customer", "product"):
            raise ValueError(entity_type)
        self.s, self.type = session, entity_type
        self._exact: dict[str, str] = {}
        self._labels: dict[str, str] = {}   # candidate text -> entity id (for fuzzy)
        self._display: dict[str, str] = {}  # entity id -> text for explanations
        self._aliases: dict[str, EntityAlias] = {}
        self._build()

    def _key(self, raw: str) -> str:
        return (normalise_product_ref(raw) or "") if self.type == "product" else \
            re.sub(r"\s+", "", raw.strip().upper())

    def _build(self) -> None:
        model = Product if self.type == "product" else Customer
        for row in self.s.scalars(select(model)):
            ref = row.code if self.type == "product" else (row.source_ref or "")
            if ref:
                self._exact[self._key(ref)] = row.id
                self._labels[_norm_text(ref)] = row.id
            self._exact.setdefault(_norm_text(row.name), row.id)
            self._labels[_norm_text(row.name)] = row.id
            self._display[row.id] = f"{ref} / {row.name}"
        for a in self.s.scalars(select(EntityAlias).where(EntityAlias.entity_type == self.type)):
            self._aliases[a.alias_norm] = a

    def resolve(self, raw: str | None) -> Match:
        if raw is None or not raw.strip():
            return Match(None, "none")
        hit = self._exact.get(self._key(raw)) or self._exact.get(_norm_text(raw))
        if hit:
            return Match(hit, "exact" if self._key(raw) in self._exact else "normalised", 1.0)
        norm = _norm_text(raw)
        alias = self._aliases.get(norm)
        if alias is not None:
            if alias.status in ("auto", "confirmed") and alias.entity_id:
                return Match(alias.entity_id, "alias", alias.score, alias.alternatives or [])
            return Match(None, "fuzzy_proposed" if alias.status == "proposed" else "none",
                         alias.score, alias.alternatives or [])
        scored: dict[str, float] = {}
        for text, eid in self._labels.items():
            sc = fuzz.token_sort_ratio(norm, text) / 100.0
            if sc > scored.get(eid, 0.0):
                scored[eid] = sc
        ranked = sorted(scored.items(), key=lambda kv: -kv[1])[:5]
        alts = [{"entity_id": e, "label": self._display[e], "score": round(sc, 4)}
                for e, sc in ranked if sc >= PROPOSE_AT]
        if not alts:
            return Match(None, "none", ranked[0][1] if ranked else None)
        best = alts[0]
        ambiguous = len(alts) > 1 and best["score"] - alts[1]["score"] < AMBIGUITY_GAP
        if ambiguous:
            self._record(raw, norm, None, "ambiguous", best["score"], alts, "proposed")
            return Match(None, "ambiguous", best["score"], alts)
        if best["score"] >= AUTO_AT:
            self._record(raw, norm, best["entity_id"], "fuzzy_auto", best["score"], alts, "auto")
            return Match(best["entity_id"], "fuzzy_auto", best["score"], alts)
        self._record(raw, norm, best["entity_id"], "fuzzy_proposed", best["score"], alts,
                     "proposed")
        return Match(None, "fuzzy_proposed", best["score"], alts)

    def _record(self, raw, norm, entity_id, method, score, alts, status) -> None:
        a = EntityAlias(entity_type=self.type, alias_text=raw, alias_norm=norm,
                        entity_id=entity_id, status=status, method=method, score=score,
                        alternatives=alts)
        self.s.add(a)
        self.s.flush()
        self._aliases[norm] = a
        audit.record(self.s, "system", f"alias.{status}", f"entity_alias:{a.id}", None,
                     {"type": self.type, "alias": raw, "entity_id": entity_id,
                      "method": method, "score": score, "alternatives": alts})


def confirm_alias(session: Session, alias_id: str, actor: str, actor_role: str,
                  entity_id: str) -> EntityAlias:
    """Data admin confirms a proposed alias (merges below 0.98 need confirmation)."""
    if actor_role != "DA":
        raise ValidationFailed("only a data admin can confirm an alias")
    a = session.get(EntityAlias, alias_id)
    if a is None:
        raise ValidationFailed("alias not found")
    before = {"status": a.status, "entity_id": a.entity_id}
    a.status, a.entity_id, a.decided_by = "confirmed", entity_id, actor
    audit.record(session, actor, "alias.confirm", f"entity_alias:{a.id}", before,
                 {"status": a.status, "entity_id": entity_id})
    return a


def reverse_alias(session: Session, alias_id: str, actor: str) -> EntityAlias:
    """Merges are reversible: the alias stops resolving; no record was overwritten."""
    a = session.get(EntityAlias, alias_id)
    if a is None:
        raise ValidationFailed("alias not found")
    before = {"status": a.status}
    a.status, a.decided_by = "reversed", actor
    audit.record(session, actor, "alias.reverse", f"entity_alias:{a.id}", before,
                 {"status": "reversed"})
    return a
