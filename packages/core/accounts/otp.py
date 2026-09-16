"""One-time-code issuance and verification.

Abuse limits, and why they hold:

- Issuance and verification are serialised per destination with a
  transaction-scoped Postgres advisory lock (`_lock_destination`). Without it,
  concurrent requests each read the "recent challenges" count before any of
  them commits, so a burst of parallel calls can each pass the rate-limit
  check and all succeed — this was proven with 6 parallel requests all
  issuing a code for the same destination. Locking per destination at the
  start of the transaction means every rival waits for the current one to
  commit (or roll back) before it can count anything, closing that window.
- `MAX_CHALLENGES_PER_WINDOW` (3 per 15 minutes) bounds how fast someone can
  request codes; `MAX_CHALLENGES_PER_DAY` (10 per 24h) bounds the total for a
  day even if requests are spread out to dodge the 15-minute window.
- `MAX_ATTEMPTS` (5 per challenge) bounds guesses against one code, but a new
  challenge resets that counter — so `MAX_FAILED_ATTEMPTS_PER_DAY` (15 per 24h,
  counting only challenges never successfully consumed) bounds total guesses
  against a destination across every challenge issued to it that day.
- Worst case: at most 15 guesses/day against a uniformly random 6-digit code
  (1 in 10**6) gives a per-year compromise probability of
  1 - (1 - 15/10**6)**365 ≈ 0.546%.
"""

import hashlib
import hmac
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.core.accounts.models import OtpChallenge

logger = logging.getLogger("rera.accounts")

Channel = Literal["sms", "email"]

OTP_TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5
MAX_CHALLENGES_PER_WINDOW = 3
CHALLENGE_WINDOW = timedelta(minutes=15)
MAX_CHALLENGES_PER_DAY = 10
MAX_FAILED_ATTEMPTS_PER_DAY = 15
LOCKOUT_WINDOW = timedelta(hours=24)


class OtpError(ValueError):
    """Base class for one-time-code failures."""


class TooManyRequests(OtpError):
    pass


class InvalidCode(OtpError):
    pass


@dataclass(frozen=True)
class VerifiedIdentity:
    channel: Channel
    destination: str


class OtpSender(Protocol):
    def send(self, channel: Channel, destination: str, code: str) -> None: ...


class ConsoleOtpSender:
    """Development only: writes the code to the log instead of sending it."""

    def send(self, channel: Channel, destination: str, code: str) -> None:
        logger.warning("DEV OTP for %s via %s: %s", destination, channel, code)


def hash_code(code: str, *, secret: bytes, challenge_id: uuid.UUID) -> str:
    message = f"{challenge_id}:{code}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _lock_destination(session: Session, destination: str) -> None:
    """Serialise OTP work per destination until the transaction ends."""
    session.execute(select(func.pg_advisory_xact_lock(func.hashtext(destination))))


def _failed_attempts(session: Session, destination: str, now: datetime) -> int:
    """Sum of `attempts` for this destination's never-consumed challenges in the lockout window."""
    total = session.scalar(
        select(func.coalesce(func.sum(OtpChallenge.attempts), 0))
        .select_from(OtpChallenge)
        .where(
            OtpChallenge.destination == destination,
            OtpChallenge.created_at > now - LOCKOUT_WINDOW,
            OtpChallenge.consumed_at.is_(None),
        )
    )
    return total or 0


def request_otp(
    session: Session,
    *,
    channel: Channel,
    destination: str,
    secret: bytes,
    sender: OtpSender,
    now: datetime,
) -> uuid.UUID:
    """Issue a code for an already-normalised destination and send it."""
    _lock_destination(session, destination)

    recent = session.scalar(
        select(func.count())
        .select_from(OtpChallenge)
        .where(
            OtpChallenge.destination == destination,
            OtpChallenge.created_at > now - CHALLENGE_WINDOW,
        )
    )
    daily = session.scalar(
        select(func.count())
        .select_from(OtpChallenge)
        .where(
            OtpChallenge.destination == destination,
            OtpChallenge.created_at > now - LOCKOUT_WINDOW,
        )
    )
    if (recent or 0) >= MAX_CHALLENGES_PER_WINDOW or (daily or 0) >= MAX_CHALLENGES_PER_DAY:
        raise TooManyRequests("too many codes requested; please try again later")
    if _failed_attempts(session, destination, now) >= MAX_FAILED_ATTEMPTS_PER_DAY:
        raise TooManyRequests("too many failed attempts; please try again later")

    challenge_id = uuid.uuid4()
    code = f"{secrets.randbelow(10**6):06d}"
    session.add(
        OtpChallenge(
            id=challenge_id,
            channel=channel,
            destination=destination,
            code_hash=hash_code(code, secret=secret, challenge_id=challenge_id),
            expires_at=now + OTP_TTL,
            attempts=0,
            created_at=now,
        )
    )
    session.flush()
    sender.send(channel, destination, code)
    return challenge_id


def verify_otp(
    session: Session,
    *,
    challenge_id: uuid.UUID,
    code: str,
    secret: bytes,
    now: datetime,
) -> VerifiedIdentity:
    """Consume a challenge if `code` matches.

    A wrong code increments the attempt counter before `InvalidCode` is raised.
    The caller must COMMIT even when `InvalidCode` is raised, or failed attempts
    are not counted.
    """
    challenge = session.get(OtpChallenge, challenge_id, with_for_update=True)
    if challenge is None or challenge.consumed_at is not None or challenge.expires_at <= now:
        raise InvalidCode("this code is invalid or has expired")

    _lock_destination(session, challenge.destination)

    if challenge.attempts >= MAX_ATTEMPTS:
        raise InvalidCode("too many attempts; please request a new code")
    if _failed_attempts(session, challenge.destination, now) >= MAX_FAILED_ATTEMPTS_PER_DAY:
        raise InvalidCode("too many failed attempts; please try again later")

    challenge.attempts += 1
    expected = hash_code(code, secret=secret, challenge_id=challenge.id)
    if not hmac.compare_digest(challenge.code_hash, expected):
        session.flush()
        raise InvalidCode("this code is invalid or has expired")

    challenge.consumed_at = now
    session.flush()
    channel: Channel = "sms" if challenge.channel == "sms" else "email"
    return VerifiedIdentity(channel=channel, destination=challenge.destination)
