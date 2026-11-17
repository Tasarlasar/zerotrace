"""Keyword rules and the safety flag (FR-012, TRD 13.4). Safety is biased toward false positives."""
from __future__ import annotations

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
    low = f" {text.casefold()} "
    return [w.strip() for w in rules["safety_keywords"] if w.casefold() in low]
