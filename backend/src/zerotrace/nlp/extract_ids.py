"""Extract identifiers and quantities from free text as *unconfirmed* candidates (FR-013).

Nothing returned here is ever a confirmed value; callers store it as a candidate only.
"""
from __future__ import annotations

import re

from zerotrace.ingestion.normalise import normalise_batch_code

_BATCH_KW = re.compile(
    r"\b(?:batch|b/no|bn)\s*(?:no\.?|number|#|:)?\s*([A-Z]{0,3}[-\s]?\d{2,8}[A-Z]?)\b", re.I)
_BATCH_BARE = re.compile(r"\b(B[-\s]?\d{2,6})\b", re.I)
_LOT = re.compile(r"\blot\s*(?:no\.?|number|#|:)?\s*([A-Z]{0,3}[-\s]?\d{2,8})\b", re.I)
_SERIAL = re.compile(r"\bserial\s*(?:no\.?|number|#|:)?\s*([A-Z]{0,3}[-]?\d{3,10})\b", re.I)
_DELIVERY = re.compile(r"\b(?:delivery|dn|invoice)\s*(?:no\.?|number|#|:)?\s*([A-Z]{0,4}[-]?\d{3,10})\b", re.I)
_QTY = re.compile(r"\b(\d{1,6})\s*(?:units?|pcs|pieces|cases?|bottles?|packs?|bags?)\b", re.I)


def extract_identifiers(text: str) -> dict[str, list[dict]]:
    found: dict[str, list[dict]] = {"batch": [], "lot": [], "serial": [], "delivery": [],
                                    "quantity": []}

    def add(kind: str, raw: str, norm: str | None = None) -> None:
        norm = norm if norm is not None else raw.strip().upper()
        if all(x["normalised"] != norm for x in found[kind]):
            found[kind].append({"raw": raw.strip(), "normalised": norm, "confirmed": False})

    for m in _BATCH_KW.finditer(text):
        add("batch", m.group(1), normalise_batch_code(m.group(1)))
    for m in _BATCH_BARE.finditer(text):
        add("batch", m.group(1), normalise_batch_code(m.group(1)))
    for m in _LOT.finditer(text):
        add("lot", m.group(1), re.sub(r"\s+", "", m.group(1)).upper())
    for m in _SERIAL.finditer(text):
        add("serial", m.group(1), str(int(re.sub(r"\D", "", m.group(1)))))
    for m in _DELIVERY.finditer(text):
        add("delivery", m.group(1))
    for m in _QTY.finditer(text):
        add("quantity", m.group(1), m.group(1))
    return {k: v for k, v in found.items() if v}
