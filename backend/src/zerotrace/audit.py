"""Hash-chained, append-only audit log (NFR-011, FR-101).

Each event stores prev_hash and hash = SHA-256(prev_hash + canonical JSON of the event).
UPDATE/DELETE on audit_event are blocked by SQLite triggers (see db.TRIGGERS).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.models import AuditEvent

GENESIS = "0" * 64


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def _digest(prev_hash: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + _canonical(payload)).encode()).hexdigest()


def _payload(ev: AuditEvent) -> dict[str, Any]:
    at = ev.at.isoformat() if isinstance(ev.at, datetime) else str(ev.at)
    return {
        "at": at, "actor": ev.actor, "action": ev.action, "entity": ev.entity,
        "before": ev.before, "after": ev.after,
    }


def record(
    session: Session, actor: str, action: str, entity: str,
    before: dict | None = None, after: dict | None = None,
) -> AuditEvent:
    last = session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc())).first()
    prev = last.hash if last else GENESIS
    ev = AuditEvent(
        at=datetime.now().replace(microsecond=0), actor=actor, action=action, entity=entity,
        before=before, after=after, prev_hash=prev, hash="",
    )
    ev.hash = _digest(prev, _payload(ev))
    session.add(ev)
    session.flush()
    return ev


def verify_chain(session: Session) -> tuple[bool, int | None]:
    """Return (ok, first_bad_event_id)."""
    prev = GENESIS
    for ev in session.scalars(select(AuditEvent).order_by(AuditEvent.id)):
        if ev.prev_hash != prev or ev.hash != _digest(prev, _payload(ev)):
            return False, ev.id
        prev = ev.hash
    return True, None
