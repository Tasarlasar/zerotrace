"""Suspect serial ranges from complaints (FR-034). Serials the customer did not report are never
inferred; units outside the suspect range stay 'unverified', not cleared."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.ingestion.normalise import split_serials
from zerotrace.models import Batch, Complaint, SerialRange


def batch_serial_bounds(session: Session, batch_id: str) -> tuple[int, int] | None:
    rows = session.scalars(select(SerialRange).where(SerialRange.batch_id == batch_id)).all()
    rows = [r for r in rows if r.serial_from is not None and r.serial_to is not None]
    return (min(r.serial_from for r in rows), max(r.serial_to for r in rows)) if rows else None


def suspect_range(session: Session, batch_id: str, complaints: list[Complaint]) -> dict | None:
    """Min and max of complaint serials that fall inside the batch's serial range.
    Returns None when no complaint on the batch reports a usable serial."""
    bounds = batch_serial_bounds(session, batch_id)
    if bounds is None:
        return None
    serials, refs = [], []
    for c in complaints:
        for n in split_serials(c.reported_serial_text):
            if bounds[0] <= n <= bounds[1]:
                serials.append(n)
                refs.append(c.source_id)
    if not serials:
        return None
    b = session.get(Batch, batch_id)
    return {"batch_id": batch_id, "batch_code": b.batch_code, "from": min(serials),
            "to": max(serials), "batch_range": list(bounds), "complaint_refs": sorted(set(refs)),
            "basis": [f"batch:{batch_id}"] + [f"complaint:{c.id}" for c in complaints
                                              if c.source_id in refs],
            "run_id": b.production_run_id}
