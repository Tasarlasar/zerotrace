"""Shared API helpers: sessions, the write lock, pagination and role-based redaction."""
from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from sqlalchemy.orm import Session

from zerotrace import rbac
from zerotrace.db import session_scope
from zerotrace.errors import ZeroTraceError
from zerotrace.models import Customer

# One writer at a time. The in-memory vector index and SQLite's single writer both need it.
WRITE_LOCK = threading.RLock()
DEFAULT_PAGE, MAX_PAGE = 50, 200


class ServiceUnavailable(ZeroTraceError):
    code = "service_unavailable"
    status = 503


class NotFound(ZeroTraceError):
    code = "not_found"
    status = 404


def read(request: Request):
    return session_scope(request.app.state.engine)


@contextmanager
def write(request: Request) -> Iterator[Session]:
    with WRITE_LOCK, session_scope(request.app.state.engine) as s:
        yield s


def models(request: Request):
    m = getattr(request.app.state, "models", None)
    if m is None:
        raise ServiceUnavailable("models are not loaded; run `zerotrace-cli train-models` and restart the API")
    return m


def page(limit: int | None, offset: int | None) -> tuple[int, int]:
    limit = DEFAULT_PAGE if limit is None else max(1, min(limit, MAX_PAGE))
    return limit, max(0, offset or 0)


def need(obj, what: str):
    if obj is None:
        raise NotFound(f"{what} not found")
    return obj


def customer_view(session: Session, customer_id: str | None, role: str) -> dict | None:
    """EXEC sees no customer fields. Roles without PII access see the reference only. Contact
    details are never returned by the API."""
    if not customer_id or not rbac.can(role, "complaint.view"):
        return None
    c = session.get(Customer, customer_id)
    if c is None:
        return None
    out = {"id": c.id, "ref": c.source_ref}
    if rbac.can(role, "complaint.view_pii"):
        out.update({"name": c.name, "region": c.region, "has_contact": bool(c.contact)})
    return out
