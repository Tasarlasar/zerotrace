"""Normalisation of batch codes, product references and dates (FR-006, TRD 5.2).

Raw strings are always kept by the caller; these functions only compute canonical keys.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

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


_DMY = ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y")
_MDY = ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%m-%d-%Y", "%m.%d.%Y")
DATE_ORDERS = ("iso", "dmy", "mdy", "excel")


def parse_datetime_profile(raw, order: str = "iso") -> datetime | None:
    """Parse a source date under a mapping profile's declared order (FR-006).

    `order` is 'iso' (unambiguous formats only), 'dmy' (DD/MM/YYYY), 'mdy' (MM/DD/YYYY) or
    'excel' (serial day numbers). Day/month order is never guessed: slashed dates are only
    accepted when the profile says which order they use. Unparseable input returns None so the
    caller can flag it; it is never defaulted.
    """
    if order not in DATE_ORDERS:
        raise ValueError(f"unknown date order {order!r}")
    if isinstance(raw, datetime):
        return raw
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if order == "excel":
        try:
            serial = float(s)
        except ValueError:
            return parse_datetime(s)
        if not 1 <= serial < 80000:
            return None
        return datetime(1899, 12, 30) + timedelta(days=serial)
    parsed = parse_datetime(s)
    if parsed is not None:
        return parsed
    formats = _DMY if order == "dmy" else _MDY if order == "mdy" else ()
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def split_serials(raw: str | None) -> list[int]:
    """'Z-004412' -> [4412]; '4590' -> [4590]; '4400-4410' is not expanded (returns both ends)."""
    if not raw:
        return []
    return [int(x) for x in re.findall(r"\d+", raw)]
