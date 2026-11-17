import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from zerotrace import audit


def _fill(engine, n=3):
    with Session(engine) as s:
        for i in range(n):
            audit.record(s, "qm1", "test.action", f"thing:{i}", {"a": i}, {"a": i + 1})
        s.commit()


def test_chain_verifies(engine):
    _fill(engine)
    with Session(engine) as s:
        assert audit.verify_chain(s) == (True, None)


def test_update_and_delete_blocked_by_trigger(engine):
    _fill(engine)
    with engine.begin() as c, pytest.raises(Exception, match="append-only"):
        c.execute(text("UPDATE audit_event SET actor='evil' WHERE id=1"))
    with engine.begin() as c, pytest.raises(Exception, match="append-only"):
        c.execute(text("DELETE FROM audit_event WHERE id=1"))


def test_tampering_is_detected_when_triggers_are_bypassed(engine):
    _fill(engine)
    with engine.begin() as c:
        c.execute(text("DROP TRIGGER audit_event_no_update"))
        c.execute(text("UPDATE audit_event SET actor='evil' WHERE id=2"))
    with Session(engine) as s:
        assert audit.verify_chain(s) == (False, 2)
