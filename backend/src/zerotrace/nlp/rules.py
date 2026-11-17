"""Keyword rules and the safety flag (FR-012, TRD 13.4). Safety is biased toward false positives."""
from __future__ import annotations

import re

from zerotrace import config


def load_rules(directory=None) -> dict:
    return config.load_yaml("rules", directory)


def keyword_hits(text: str, rules: dict) -> dict[str, list[str]]:
    low = f" {text.casefold()} "
    out: dict[str, list[str]] = {}
    for cat, words in rules["keyword_rules"].items():
        hit = [w for w in words if w.casefold() in low]
        if hit:
            out[cat] = hit
    return out


def safety_hits(text: str, rules: dict) -> list[str]:
    """A keyword must start at a word start; one written with a trailing space must also end a word,
    so "ill " matches "ill" but not "will" (a substring match flagged "will not close" as illness)."""
    low = text.casefold()
    hits = []
    for w in rules["safety_keywords"]:
        core = re.escape(w.strip().casefold())
        if re.search(rf"(?<!\w){core}" + (r"(?!\w)" if w.endswith(" ") else ""), low):
            hits.append(w.strip())
    return hits
