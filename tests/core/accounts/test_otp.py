import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from packages.core.accounts.models import OtpChallenge
from packages.core.accounts.otp import (
    MAX_ATTEMPTS,
    MAX_CHALLENGES_PER_WINDOW,
    OTP_TTL,
    Channel,
    InvalidCode,
    TooManyRequests,
    VerifiedIdentity,
    hash_code,
    request_otp,
    verify_otp,
)

SECRET = b"test-secret"
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[Channel, str, str]] = []

    def send(self, channel: Channel, destination: str, code: str) -> None:
        self.sent.append((channel, destination, code))

    @property
    def last_code(self) -> str:
        return self.sent[-1][2]


def _email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


def _issue(
    session: Session, sender: RecordingSender, destination: str, now: datetime = NOW
) -> uuid.UUID:
    return request_otp(
        session, channel="email", destination=destination, secret=SECRET, sender=sender, now=now
    )


def test_request_sends_a_six_digit_code_and_stores_only_a_hash(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    code = sender.last_code
    assert len(code) == 6 and code.isdigit()
    stored = db_session.get(OtpChallenge, challenge_id)
    assert stored is not None
    assert code not in stored.code_hash
    assert stored.code_hash == hash_code(code, secret=SECRET, challenge_id=challenge_id)
    assert stored.expires_at == NOW + OTP_TTL


def test_correct_code_verifies_once(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()
    challenge_id = _issue(db_session, sender, destination)
    identity = verify_otp(
        db_session, challenge_id=challenge_id, code=sender.last_code, secret=SECRET, now=NOW
    )
    assert identity == VerifiedIdentity(channel="email", destination=destination)
    with pytest.raises(InvalidCode):
        verify_otp(
            db_session, challenge_id=challenge_id, code=sender.last_code, secret=SECRET, now=NOW
        )


def test_wrong_code_counts_an_attempt(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    wrong = "000000" if sender.last_code != "000000" else "111111"
    with pytest.raises(InvalidCode):
        verify_otp(db_session, challenge_id=challenge_id, code=wrong, secret=SECRET, now=NOW)
    # Force a reload from the database rather than the session's identity map,
    # so this actually proves the attempt was flushed, not just held in memory.
    db_session.expire_all()
    stored = db_session.get(OtpChallenge, challenge_id)
    assert stored is not None
    assert stored.attempts == 1


def test_attempts_are_capped_even_for_the_right_code(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    wrong = "000000" if sender.last_code != "000000" else "111111"
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(InvalidCode):
            verify_otp(db_session, challenge_id=challenge_id, code=wrong, secret=SECRET, now=NOW)
    with pytest.raises(InvalidCode, match="too many attempts"):
        verify_otp(
            db_session, challenge_id=challenge_id, code=sender.last_code, secret=SECRET, now=NOW
        )


def test_expired_code_is_rejected(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    with pytest.raises(InvalidCode):
        verify_otp(
            db_session,
            challenge_id=challenge_id,
            code=sender.last_code,
            secret=SECRET,
            now=NOW + OTP_TTL,
        )


def test_unknown_challenge_is_rejected(db_session: Session) -> None:
    with pytest.raises(InvalidCode):
        verify_otp(db_session, challenge_id=uuid.uuid4(), code="123456", secret=SECRET, now=NOW)


def test_requests_are_rate_limited_per_destination(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()
    for i in range(MAX_CHALLENGES_PER_WINDOW):
        _issue(db_session, sender, destination, now=NOW + timedelta(minutes=i))
    with pytest.raises(TooManyRequests):
        _issue(db_session, sender, destination, now=NOW + timedelta(minutes=5))
    _issue(db_session, sender, _email(), now=NOW + timedelta(minutes=5))  # others unaffected
    _issue(db_session, sender, destination, now=NOW + timedelta(minutes=20))  # window passed


def test_hash_is_bound_to_the_challenge_and_the_secret() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    assert hash_code("123456", secret=SECRET, challenge_id=a) == hash_code(
        "123456", secret=SECRET, challenge_id=a
    )
    assert hash_code("123456", secret=SECRET, challenge_id=a) != hash_code(
        "123456", secret=SECRET, challenge_id=b
    )
    assert hash_code("123456", secret=SECRET, challenge_id=a) != hash_code(
        "123456", secret=b"other", challenge_id=a
    )
