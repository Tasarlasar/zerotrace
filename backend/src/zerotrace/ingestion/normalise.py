"""Normalisation of batch codes, product references and dates (FR-006, TRD 5.2).

Raw strings are always kept by the caller; these functions only compute canonical keys.
"""
from __future__ import annotations

import re
from datetime import datetime

_BATCH_SEP = re.compile(r"[\s\-_./]+")
_BATCH_PREFIX = re.compile(r"^(?:BATCH|LOT|BN|B/NO|BATCHNO|BATCHNUMBER)[:#]?", re.I)


def normalise_batch_code(raw: str | None) -> str | None:
    """'B-0401', 'b401', ' B 401 ' -> 'B401'. Returns None for blank input.

    Normalisation is only meaningful within one product (TRD 5.2); callers must qualify.
    """
    if raw is None:
        return None
    s = _BATCH_SEP.sub("", raw.strip()).upper()
    s = _BATCH_PREFIX.sub("", s)
    if not s:
        return None
    m = re.match(r"^([A-Z]*)0*(\d+)$", s)
    if m:
        return f"{m.group(1)}{m.group(2)}"
    return s


def normalise_product_ref(raw: str | None) -> str | None:
    """'Product X', 'PRODUCT-X', ' x ' -> 'X'; 'P-007' / 'p007' -> 'P007'."""
    if raw is None:
        return None
    s = raw.strip().upper()
    s = re.sub(r"^PRODUCT[\s\-_:]*", "", s)
    s = re.sub(r"[\s\-_]+", "", s)
    return s or None


DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M",
    "%d-%b-%Y %H:%M",
    "%d-%b-%Y",
)


def parse_datetime(raw: str | None) -> datetime | None:
    """Parse the unambiguous formats the sources use. Never guesses day/month order."""
    if raw is None or not raw.strip():
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw.strip(), fmt)
        except ValueError:
            continue
    return None
