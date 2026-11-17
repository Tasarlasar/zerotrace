"""In-app alerts (plan decision 7). One alert per dedupe key, so a repeated check never spams."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.models import Alert


def raise_alert(session: Session, kind: str, severity: str, message: str, *,
                incident_id: str | None = None, complaint_id: str | None = None,
                target_role: str | None = None, dedupe_key: str | None = None) -> Alert:
    if dedupe_key:
        existing = session.scalars(select(Alert).where(Alert.dedupe_key == dedupe_key)).first()
        if existing:
            return existing
    a = Alert(kind=kind, severity=severity, message=message, incident_id=incident_id,
              complaint_id=complaint_id, target_role=target_role, dedupe_key=dedupe_key,
              source_system="zerotrace")
    session.add(a)
    session.flush()
    return a
