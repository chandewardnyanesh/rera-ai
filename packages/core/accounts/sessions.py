import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.core.accounts.models import AuthSession, User

SESSION_TTL = timedelta(days=30)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(
    session: Session, *, user: User, now: datetime, ttl: timedelta = SESSION_TTL
) -> str:
    """Return a new bearer token. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    session.add(
        AuthSession(
            id=uuid.uuid4(),
            user_id=user.id,
            token_hash=_hash(token),
            created_at=now,
            expires_at=now + ttl,
        )
    )
    session.flush()
    return token


def resolve_session(session: Session, *, token: str, now: datetime) -> User | None:
    row = session.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token)))
    if row is None or row.revoked_at is not None or row.expires_at <= now:
        return None
    return session.get(User, row.user_id)


def revoke_session(session: Session, *, token: str, now: datetime) -> None:
    row = session.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token)))
    if row is not None and row.revoked_at is None:
        row.revoked_at = now
        session.flush()
