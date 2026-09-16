import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.core.accounts.models import AuthSession, OtpChallenge, User

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _phone() -> str:
    return f"+91{uuid.uuid4().int % 4 + 6}{uuid.uuid4().int % 10**9:09d}"


def test_user_with_a_phone_is_stored(db_session: Session) -> None:
    user = User(id=uuid.uuid4(), phone_e164=_phone())
    db_session.add(user)
    db_session.flush()
    assert db_session.get(User, user.id) is not None
    assert user.created_at is not None


def test_user_needs_a_phone_or_an_email(db_session: Session) -> None:
    db_session.add(User(id=uuid.uuid4()))
    with pytest.raises(IntegrityError, match="has_contact"):
        db_session.flush()


def test_phone_is_unique(db_session: Session) -> None:
    phone = _phone()
    db_session.add(User(id=uuid.uuid4(), phone_e164=phone))
    db_session.flush()
    db_session.add(User(id=uuid.uuid4(), phone_e164=phone))
    with pytest.raises(IntegrityError, match="uq_users_phone_e164"):
        db_session.flush()


def test_challenge_channel_is_constrained(db_session: Session) -> None:
    db_session.add(
        OtpChallenge(
            id=uuid.uuid4(),
            channel="pigeon",
            destination="x@example.com",
            code_hash="0" * 64,
            expires_at=NOW + timedelta(minutes=10),
            created_at=NOW,
        )
    )
    with pytest.raises(IntegrityError, match="known_channel"):
        db_session.flush()


def test_email_must_be_lowercase(db_session: Session) -> None:
    db_session.add(User(id=uuid.uuid4(), email="Buyer@Example.com"))
    with pytest.raises(IntegrityError, match="email_is_lowercase"):
        db_session.flush()


@pytest.mark.parametrize(
    "phone",
    ["9820012345", "+1415555010", "+915820012345", "+91982001234"],
)
def test_phone_must_be_indian_e164(db_session: Session, phone: str) -> None:
    db_session.add(User(id=uuid.uuid4(), phone_e164=phone))
    with pytest.raises(IntegrityError, match="phone_is_indian_e164"):
        db_session.flush()


def test_valid_indian_phone_is_accepted(db_session: Session) -> None:
    db_session.add(User(id=uuid.uuid4(), phone_e164="+919820012345"))
    db_session.flush()


def test_session_token_hash_is_unique(db_session: Session) -> None:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com")
    db_session.add(user)
    db_session.flush()
    for _ in range(2):
        db_session.add(
            AuthSession(
                id=uuid.uuid4(),
                user_id=user.id,
                token_hash="a" * 64,
                created_at=NOW,
                expires_at=NOW + timedelta(days=30),
            )
        )
    with pytest.raises(IntegrityError, match="uq_auth_sessions_token_hash"):
        db_session.flush()
