"""Engine/session setup, schema creation and DB-level integrity triggers."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from zerotrace import config

SCHEMA_VERSION = 1

TRIGGERS = [
    # Audit log is append-only (NFR-011).
    """CREATE TRIGGER IF NOT EXISTS audit_event_no_update BEFORE UPDATE ON audit_event
       BEGIN SELECT RAISE(ABORT, 'audit_event is append-only'); END""",
    """CREATE TRIGGER IF NOT EXISTS audit_event_no_delete BEFORE DELETE ON audit_event
       BEGIN SELECT RAISE(ABORT, 'audit_event is append-only'); END""",
    # Raw complaint text is immutable (TRD 5.1).
    """CREATE TRIGGER IF NOT EXISTS complaint_raw_text_immutable
       BEFORE UPDATE OF raw_text ON complaint
       WHEN OLD.raw_text IS NOT NEW.raw_text
       BEGIN SELECT RAISE(ABORT, 'complaint.raw_text is immutable'); END""",
]


def make_engine(url: str | None = None) -> Engine:
    url = url or config.DB_URL
    if url.startswith("sqlite:///") and ":memory:" not in url:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, future=True)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    return engine


def init_db(engine: Engine) -> None:
    """Create all tables, triggers and the schema_version row (idempotent)."""
    from zerotrace.models import Base, SchemaVersion

    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for stmt in TRIGGERS:
            conn.execute(text(stmt))
    with Session(engine) as s:
        if s.get(SchemaVersion, SCHEMA_VERSION) is None:
            s.add(SchemaVersion(version=SCHEMA_VERSION, description="initial TRD 5.1 entity model"))
            s.commit()


def drop_db(engine: Engine) -> None:
    from zerotrace.models import Base

    with engine.begin() as conn:
        for t in ("audit_event_no_update", "audit_event_no_delete", "complaint_raw_text_immutable"):
            conn.execute(text(f"DROP TRIGGER IF EXISTS {t}"))
    Base.metadata.drop_all(engine)


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    s = Session(engine, expire_on_commit=False)
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
