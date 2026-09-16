import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from packages.core.accounts.models import OtpChallenge
from packages.core.accounts.otp import (
    CHALLENGE_WINDOW,
    LOCKOUT_WINDOW,
    MAX_ATTEMPTS,
    MAX_CHALLENGES_PER_DAY,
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
from packages.core.db import SessionFactory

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


def test_code_is_valid_until_just_before_expiry(db_session: Session) -> None:
    sender = RecordingSender()
    challenge_id = _issue(db_session, sender, _email())
    identity = verify_otp(
        db_session,
        challenge_id=challenge_id,
        code=sender.last_code,
        secret=SECRET,
        now=NOW + OTP_TTL - timedelta(microseconds=1),
    )
    assert identity.destination


def test_rate_limit_window_boundary_is_exclusive(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()
    _issue(db_session, sender, destination, now=NOW)
    _issue(db_session, sender, destination, now=NOW + timedelta(minutes=1))
    _issue(db_session, sender, destination, now=NOW + timedelta(minutes=2))
    # The NOW challenge no longer counts because the comparison is strict (`>`).
    _issue(db_session, sender, destination, now=NOW + CHALLENGE_WINDOW)


def test_daily_challenge_cap(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()
    spacing = timedelta(minutes=20)
    for i in range(MAX_CHALLENGES_PER_DAY):
        _issue(db_session, sender, destination, now=NOW + i * spacing)
    with pytest.raises(TooManyRequests):
        _issue(db_session, sender, destination, now=NOW + MAX_CHALLENGES_PER_DAY * spacing)
    # By 24h + 1 minute after the first challenge, it has aged out of the
    # daily window, so the cap has room again.
    _issue(db_session, sender, destination, now=NOW + LOCKOUT_WINDOW + timedelta(minutes=1))


def test_failed_attempts_lock_out_the_destination(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()

    def _wrong(challenge_id: uuid.UUID, now: datetime) -> None:
        with pytest.raises(InvalidCode):
            verify_otp(db_session, challenge_id=challenge_id, code="000000", secret=SECRET, now=now)

    a = _issue(db_session, sender, destination, now=NOW)
    for _ in range(5):
        _wrong(a, NOW + timedelta(minutes=1))

    b = _issue(db_session, sender, destination, now=NOW + timedelta(minutes=6))
    for _ in range(5):
        _wrong(b, NOW + timedelta(minutes=7))

    c = _issue(db_session, sender, destination, now=NOW + timedelta(minutes=12))
    # Created before the 15th failure lands, per the scenario.
    d = _issue(db_session, sender, destination, now=NOW + timedelta(minutes=16))
    d_code = sender.last_code

    for _ in range(5):
        _wrong(c, NOW + timedelta(minutes=17))

    with pytest.raises(TooManyRequests, match="failed attempts"):
        _issue(db_session, sender, destination, now=NOW + timedelta(minutes=25))

    with pytest.raises(InvalidCode, match="failed attempts"):
        verify_otp(
            db_session,
            challenge_id=d,
            code=d_code,
            secret=SECRET,
            now=NOW + timedelta(minutes=24),
        )


def test_successful_verification_does_not_count_as_a_failure(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()

    def _wrong(challenge_id: uuid.UUID, now: datetime) -> None:
        with pytest.raises(InvalidCode):
            verify_otp(db_session, challenge_id=challenge_id, code="000000", secret=SECRET, now=now)

    a = _issue(db_session, sender, destination, now=NOW)
    for _ in range(5):
        _wrong(a, NOW + timedelta(minutes=1))

    b = _issue(db_session, sender, destination, now=NOW + timedelta(minutes=6))
    for _ in range(5):
        _wrong(b, NOW + timedelta(minutes=7))

    c = _issue(db_session, sender, destination, now=NOW + timedelta(minutes=12))
    for _ in range(4):
        _wrong(c, NOW + timedelta(minutes=13))

    d = _issue(db_session, sender, destination, now=NOW + timedelta(minutes=16))
    verify_otp(
        db_session,
        challenge_id=d,
        code=sender.last_code,
        secret=SECRET,
        now=NOW + timedelta(minutes=17),
    )

    # 14 failures on non-consumed challenges; D's single successful attempt
    # doesn't count because D is consumed. Still allowed.
    _issue(db_session, sender, destination, now=NOW + timedelta(minutes=22))


def test_new_challenge_works_after_an_old_one_hits_its_attempt_cap(db_session: Session) -> None:
    sender = RecordingSender()
    destination = _email()
    a = _issue(db_session, sender, destination, now=NOW)
    wrong = "000000"
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(InvalidCode):
            verify_otp(
                db_session,
                challenge_id=a,
                code=wrong,
                secret=SECRET,
                now=NOW + timedelta(minutes=1),
            )

    b = _issue(db_session, sender, destination, now=NOW + timedelta(minutes=2))
    identity = verify_otp(
        db_session,
        challenge_id=b,
        code=sender.last_code,
        secret=SECRET,
        now=NOW + timedelta(minutes=3),
    )
    assert identity.destination == destination


def test_parallel_requests_respect_the_rate_limit() -> None:
    destination = f"{uuid.uuid4().hex}@example.com"
    now = datetime.now(UTC)
    n = 6
    barrier = threading.Barrier(n)
    results: list[str] = []
    results_lock = threading.Lock()

    class SlowSender:
        def send(self, channel: Channel, destination: str, code: str) -> None:
            time.sleep(0.2)

    def worker() -> None:
        session = SessionFactory()
        try:
            barrier.wait()
            try:
                request_otp(
                    session,
                    channel="email",
                    destination=destination,
                    secret=SECRET,
                    sender=SlowSender(),
                    now=now,
                )
                session.commit()
                outcome = "issued"
            except TooManyRequests:
                session.rollback()
                outcome = "limited"
            with results_lock:
                results.append(outcome)
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(n)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert results.count("issued") == MAX_CHALLENGES_PER_WINDOW
    finally:
        cleanup = SessionFactory()
        try:
            cleanup.query(OtpChallenge).filter(OtpChallenge.destination == destination).delete()
            cleanup.commit()
        finally:
            cleanup.close()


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
