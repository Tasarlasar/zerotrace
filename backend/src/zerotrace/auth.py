"""Local accounts, Argon2 password hashing, opaque server-side sessions (30 min idle)."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.errors import AuthenticationFailed, ValidationFailed
from zerotrace.models import SessionToken, User, _now

ROLES = ("QM", "QI", "PS", "CSA", "EXEC", "DA")
IDLE_TIMEOUT = timedelta(minutes=30)
_hasher = PasswordHasher()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(session: Session, username: str, password: str, role: str) -> User:
    if role not in ROLES:
        raise ValidationFailed(f"unknown role {role!r}")
    if len(password) < 8:
        raise ValidationFailed("password must be at least 8 characters")
    user = User(username=username, password_hash=_hasher.hash(password), role=role)
    session.add(user)
    session.flush()
    audit.record(session, "system", "user.create", f"user:{user.id}", None,
                 {"username": username, "role": role})
    return user


def login(session: Session, username: str, password: str, now: datetime | None = None) -> str:
    """Return an opaque session token. Same error for unknown user and wrong password."""
    user = session.scalars(select(User).where(User.username == username)).first()
    try:
        if user is None or not user.active:
            raise VerifyMismatchError()
        _hasher.verify(user.password_hash, password)
    except VerifyMismatchError:
        raise AuthenticationFailed("invalid credentials") from None
    token = secrets.token_urlsafe(32)
    ts = now or _now()
    session.add(SessionToken(token_hash=_hash_token(token), user_id=user.id,
                             created_at=ts, last_seen_at=ts))
    session.flush()
    return token


def authenticate(session: Session, token: str, now: datetime | None = None) -> User:
    """Resolve a token to a user, enforcing idle expiry and sliding the window."""
    row = session.get(SessionToken, _hash_token(token))
    ts = now or _now()
    if row is None:
        raise AuthenticationFailed("invalid session")
    if ts - row.last_seen_at > IDLE_TIMEOUT:
        session.delete(row)
        session.flush()
        raise AuthenticationFailed("session expired")
    row.last_seen_at = ts
    user = session.get(User, row.user_id)
    if user is None or not user.active:
        raise AuthenticationFailed("invalid session")
    return user
