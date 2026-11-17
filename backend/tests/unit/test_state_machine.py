"""Incident lifecycle guards (TRD 6.3)."""
import pytest
from sqlalchemy.orm import Session

from zerotrace import rbac
from zerotrace.errors import InvalidTransition, PermissionDenied, ValidationFailed
from zerotrace.investigation import state as sm
from zerotrace.models import Incident


@pytest.fixture()
def s(engine):
    with Session(engine) as session:
        inc = Incident(title="t", status="candidate")
        session.add(inc)
        session.flush()
        session.info["inc"] = inc.id
        yield session


def test_every_transition_names_a_real_permission_held_by_someone():
    for pair, perm in sm.TRANSITIONS.items():
        assert any(rbac.can(r, perm) for r in rbac.PERMISSIONS), (pair, perm)
        assert pair[0] in sm.STATES and pair[1] in sm.STATES


def test_no_safe_state_and_closed_and_dismissed_are_terminal():
    assert not any("safe" in x for x in sm.STATES)
    assert not [p for p in sm.TRANSITIONS if p[0] in ("closed", "dismissed")]


def test_illegal_jump_lists_what_is_allowed(s):
    with pytest.raises(InvalidTransition) as e:
        sm.transition(s, s.info["inc"], "closed", "qm.iyer", "QM", "skip")
    assert e.value.details["allowed"] == ["dismissed", "triage"] and e.value.status == 409


def test_only_people_with_the_permission_can_move_it_and_a_reason_is_needed(s):
    inc = s.info["inc"]
    for role in ("PS", "CSA", "EXEC", "DA", "SYSTEM"):
        with pytest.raises(PermissionDenied):
            sm.transition(s, inc, "triage", "x", role, "go")
    with pytest.raises(ValidationFailed):
        sm.transition(s, inc, "triage", "qi.rao", "QI", "")
    assert s.get(Incident, inc).status == "candidate"
    sm.transition(s, inc, "dismissed", "qi.rao", "QI", "judged unrelated")
    with pytest.raises(InvalidTransition):
        sm.transition(s, inc, "triage", "qi.rao", "QI", "reopen")
