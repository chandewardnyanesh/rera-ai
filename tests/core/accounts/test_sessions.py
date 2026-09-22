import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.core.accounts.models import AuthSession, User
from packages.core.accounts.sessions import create_session, resolve_session, revoke_session
from packages.core.accounts.users import get_or_create_user

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


def test_get_or_create_user_is_idempotent(db_session: Session) -> None:
    destination = _email()
    first = get_or_create_user(db_session, channel="email", destination=destination)
    second = get_or_create_user(db_session, channel="email", destination=destination)
    assert first.id == second.id
    assert first.email == destination and first.phone_e164 is None


def test_sms_identity_creates_a_phone_user(db_session: Session) -> None:
    phone = "+919" + f"{uuid.uuid4().int % 10**9:09d}"
    user = get_or_create_user(db_session, channel="sms", destination=phone)
    assert user.phone_e164 == phone and user.email is None


def test_session_token_resolves_to_its_user(db_session: Session) -> None:
    user = get_or_create_user(db_session, channel="email", destination=_email())
    token = create_session(db_session, user=user, now=NOW)
    resolved = resolve_session(db_session, token=token, now=NOW)
    assert resolved is not None and resolved.id == user.id


def test_only_a_hash_of_the_token_is_stored(db_session: Session) -> None:
    user = get_or_create_user(db_session, channel="email", destination=_email())
    token = create_session(db_session, user=user, now=NOW)
    stored = db_session.scalars(select(AuthSession).where(AuthSession.user_id == user.id)).one()
    assert stored.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in stored.token_hash


def test_unknown_expired_and_revoked_tokens_do_not_resolve(db_session: Session) -> None:
    user = get_or_create_user(db_session, channel="email", destination=_email())
    token = create_session(db_session, user=user, now=NOW, ttl=timedelta(days=1))
    assert resolve_session(db_session, token="not-a-real-token", now=NOW) is None
    assert resolve_session(db_session, token=token, now=NOW + timedelta(days=1)) is None
    revoke_session(db_session, token=token, now=NOW)
    assert resolve_session(db_session, token=token, now=NOW) is None


def test_revoking_an_unknown_token_is_harmless(db_session: Session) -> None:
    revoke_session(db_session, token="nothing", now=NOW)


def test_user_lookup_returns_the_right_type(db_session: Session) -> None:
    user = get_or_create_user(db_session, channel="email", destination=_email())
    assert isinstance(user, User)
