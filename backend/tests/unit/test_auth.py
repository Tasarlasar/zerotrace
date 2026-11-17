from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from zerotrace import audit, auth
from zerotrace.errors import AuthenticationFailed, ValidationFailed
from zerotrace.models import _now


def test_password_is_hashed_with_argon2_and_login_works(engine):
    with Session(engine) as s:
        u = auth.create_user(s, "qm1", "correct-horse", "QM")
        assert u.password_hash.startswith("$argon2")
        token = auth.login(s, "qm1", "correct-horse")
        assert auth.authenticate(s, token).username == "qm1"
        assert audit.verify_chain(s)[0]


def test_wrong_password_and_unknown_user_are_indistinguishable(engine):
    with Session(engine) as s:
        auth.create_user(s, "qm1", "correct-horse", "QM")
        with pytest.raises(AuthenticationFailed) as a:
            auth.login(s, "qm1", "wrong-password")
        with pytest.raises(AuthenticationFailed) as b:
            auth.login(s, "nobody", "whatever-123")
        assert a.value.message == b.value.message


def test_idle_session_expires_after_30_minutes(engine):
    with Session(engine) as s:
        auth.create_user(s, "qm1", "correct-horse", "QM")
        t0 = _now()
        token = auth.login(s, "qm1", "correct-horse", now=t0)
        assert auth.authenticate(s, token, now=t0 + timedelta(minutes=29))
        with pytest.raises(AuthenticationFailed, match="expired"):
            auth.authenticate(s, token, now=t0 + timedelta(minutes=29 + 31))
        with pytest.raises(AuthenticationFailed):
            auth.authenticate(s, token, now=t0 + timedelta(minutes=61))


def test_unknown_token_rejected_and_role_validated(engine):
    with Session(engine) as s:
        with pytest.raises(AuthenticationFailed):
            auth.authenticate(s, "garbage")
        with pytest.raises(ValidationFailed):
            auth.create_user(s, "x", "correct-horse", "ROOT")
        with pytest.raises(ValidationFailed):
            auth.create_user(s, "x", "short", "QM")
