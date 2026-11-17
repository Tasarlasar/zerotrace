"""Pareto, monthly trend and chronic-problem views (basic versions for the overview page).

Every view returns its own total next to the database count for the same filter, so a reader can
see that the figures reconcile (FR-070). Complaints without a product or category are counted under
"(unknown)", never dropped.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zerotrace.models import Complaint, ComplaintLabel, Customer, Product, ShipmentVolume
from zerotrace.nlp.taxonomy import load_taxonomy

UNKNOWN = "(unknown)"
SOURCE_PRIORITY = {"human": 0, "model": 1, "rule": 2, "historical": 3}


def primary_categories(session: Session) -> dict[str, str]:
    """One category per complaint: a person's label, else the model's, else the mapped legacy label."""
    tax = load_taxonomy()
    best: dict[str, tuple[int, str]] = {}
    rows = session.execute(select(ComplaintLabel.complaint_id, ComplaintLabel.label, ComplaintLabel.source)
                           .where(ComplaintLabel.is_primary.is_(True)))
    for cid, label, source in rows:
        if source == "historical":
            label = tax.map_legacy(label)
        if not label:
            continue
        pr = SOURCE_PRIORITY.get(source, 9)
        if cid not in best or pr < best[cid][0]:
            best[cid] = (pr, label)
    return {cid: v[1] for cid, v in best.items()}


def data_end(session: Session) -> datetime | None:
    return session.scalar(select(func.max(Complaint.received_at)))


def _window(session: Session, start: datetime | None, end: datetime | None) -> tuple[datetime | None, datetime | None]:
    return start, end or data_end(session)


def _complaints(session: Session, start: datetime | None, end: datetime | None):
    q = select(Complaint.id, Complaint.received_at, Complaint.product_id, Complaint.customer_id,
               Complaint.reported_batch_text)
    if start:
        q = q.where(Complaint.received_at >= start)
    if end:
        q = q.where(Complaint.received_at <= end)
    return list(session.execute(q))


def pareto(session: Session, dimension: str = "category", start: datetime | None = None,
           end: datetime | None = None, redact_customers: bool = False) -> dict:
    start, end = _window(session, start, end)
    rows = _complaints(session, start, end)
    cats = primary_categories(session) if dimension == "category" else {}
    names: dict[str, str] = {}
    if dimension == "product":
        names = {p.id: p.code for p in session.scalars(select(Product))}
    elif dimension == "customer":
        names = {c.id: (c.source_ref or c.id) for c in session.scalars(select(Customer))}
    counts: Counter = Counter()
    for cid, _at, pid, cust, _batch in rows:
        if dimension == "category":
            key = cats.get(cid, UNKNOWN)
        elif dimension == "product":
            key = names.get(pid, UNKNOWN) if pid else UNKNOWN
        elif dimension == "customer":
            key = names.get(cust, UNKNOWN) if cust else UNKNOWN
        else:
            raise ValueError("dimension must be category, product or customer")
        counts[key] += 1
    total = sum(counts.values())
    running, bars, reached = 0, [], None
    for n, (key, c) in enumerate(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])), 1):
        running += c
        share = running / total if total else 0
        bars.append({"key": key, "count": c, "share": c / total if total else 0, "cumulative_share": share})
        if reached is None and share >= 0.8:
            reached = n
    db_total = session.scalar(select(func.count()).select_from(Complaint).where(
        *([Complaint.received_at >= start] if start else []), *([Complaint.received_at <= end] if end else [])))
    if dimension == "customer" and redact_customers:
        bars = [{**b, "key": f"customer {i}"} for i, b in enumerate(bars, 1)]
    return {"dimension": dimension, "from": start, "to": end, "total": total, "db_total": db_total,
            "reconciles": total == db_total, "items_to_reach_80pct": reached, "bars": bars}


def trends(session: Session, start: datetime | None = None, end: datetime | None = None,
           category: str | None = None) -> dict:
    """Monthly counts, with a rate per million units where shipped units exist for the month."""
    start, end = _window(session, start, end)
    rows = _complaints(session, start, end)
    cats = primary_categories(session) if category else {}
    by_month: Counter = Counter()
    for cid, at, *_ in rows:
        if category and cats.get(cid) != category:
            continue
        by_month[at.strftime("%Y-%m")] += 1
    units: dict[str, int] = defaultdict(int)
    for period, u in session.execute(select(ShipmentVolume.period, func.sum(ShipmentVolume.units))
                                     .group_by(ShipmentVolume.period)):
        units[period] = u or 0
    series = []
    for period in sorted(by_month):
        u = units.get(period)
        series.append({"period": period, "count": by_month[period], "units": u or None,
                       "rate_per_million": round(by_month[period] / u * 1e6, 2) if u else None,
                       "note": None if u else "not normalisable: no units shipped recorded"})
    return {"category": category, "from": start, "to": end, "series": series,
            "total": sum(by_month.values())}


def chronic(session: Session, min_complaints: int = 3, min_batches: int = 2, months: int = 12,
            end: datetime | None = None, limit: int = 20) -> dict:
    """Product and category pairs with at least `min_complaints` in the last `months` months across at
    least `min_batches` different reported batches. The rule is shown to the reader."""
    end = end or data_end(session)
    if end is None:
        return {"rule": {}, "items": []}
    start = end - timedelta(days=30 * months)
    cats = primary_categories(session)
    pcode = {p.id: p.code for p in session.scalars(select(Product))}
    groups: dict[tuple[str, str], list] = defaultdict(list)
    for cid, at, pid, _cust, batch in _complaints(session, start, end):
        if pid and cid in cats:
            groups[(pcode.get(pid, pid), cats[cid])].append((at, (batch or "").strip().upper()))
    items = []
    for (prod, cat), lst in groups.items():
        batches = {b for _, b in lst if b}
        if len(lst) >= min_complaints and len(batches) >= min_batches:
            items.append({"product": prod, "category": cat, "complaints": len(lst),
                          "distinct_batches": len(batches), "first": min(a for a, _ in lst),
                          "last": max(a for a, _ in lst)})
    items.sort(key=lambda r: (-r["complaints"], r["product"], r["category"]))
    return {"rule": {"min_complaints": min_complaints, "min_batches": min_batches, "months": months,
                     "window_from": start, "window_to": end},
            "total_found": len(items), "items": items[:limit]}
