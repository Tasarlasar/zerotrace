"""Affected customer and delivery export with role-filtered columns (FR-035)."""
from __future__ import annotations

import csv
import io

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import rbac
from zerotrace.models import IncidentScope


def export_affected_csv(session: Session, incident_id: str, role: str) -> tuple[str, dict]:
    """Return (csv_text, counts). Roles without complaint.view get no customer or delivery
    identifiers. Units are summed per status so potential never merges into confirmed."""
    rows = session.scalars(select(IncidentScope).where(
        IncidentScope.incident_id == incident_id, IncidentScope.entity_type == "delivery")).all()
    show_ids = rbac.can(role, "complaint.view")
    cols = (["customer_ref", "delivery_ref"] if show_ids else []) + [
        "batch_code", "qty", "serial_from", "serial_to", "impact_status", "basis"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    units = {"confirmed": 0, "potential": 0, "unverified": 0}
    for r in sorted(rows, key=lambda r: (r.impact_status, r.basis.get("customer_ref", ""))):
        b = r.basis
        units[r.impact_status] += b.get("qty") or 0
        w.writerow({"customer_ref": b.get("customer_ref"), "delivery_ref": b.get("delivery_ref"),
                    "batch_code": b.get("batch_code"), "qty": b.get("qty"),
                    "serial_from": b.get("serial_from"), "serial_to": b.get("serial_to"),
                    "impact_status": r.impact_status, "basis": ";".join(b.get("basis", []))})
    return buf.getvalue(), {"rows": len(rows), "units": units}
