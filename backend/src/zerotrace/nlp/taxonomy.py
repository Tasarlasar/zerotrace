"""Versioned taxonomy loaded from config/taxonomy.yaml (FR-011)."""
from __future__ import annotations

from dataclasses import dataclass

from zerotrace import config

NOVEL = "unclassified_novel"


@dataclass(frozen=True)
class Taxonomy:
    version: str
    review_threshold: float
    categories: dict[str, dict]
    legacy: dict[str, str]  # casefolded legacy label -> category

    @property
    def trainable(self) -> list[str]:
        return [c for c in self.categories if c != NOVEL]

    def map_legacy(self, label: str | None) -> str | None:
        return self.legacy.get((label or "").strip().casefold())


def load_taxonomy(directory=None) -> Taxonomy:
    data = config.load_yaml("taxonomy", directory)
    legacy = {lbl.casefold(): cat for cat, lbls in (data.get("legacy_labels") or {}).items()
              for lbl in lbls}
    return Taxonomy(str(data.get("version", "1")), float(data.get("review_confidence_threshold", 0.55)),
                    data["categories"], legacy)
