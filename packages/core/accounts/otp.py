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
    recent = session.scalar(
        select(func.count())
        .select_from(OtpChallenge)
        .where(
            OtpChallenge.destination == destination,
            OtpChallenge.created_at > now - CHALLENGE_WINDOW,
        )
    )
    if (recent or 0) >= MAX_CHALLENGES_PER_WINDOW:
        raise TooManyRequests("too many codes requested; please try again later")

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
    if challenge.attempts >= MAX_ATTEMPTS:
        raise InvalidCode("too many attempts; please request a new code")

    challenge.attempts += 1
    expected = hash_code(code, secret=secret, challenge_id=challenge.id)
    if not hmac.compare_digest(challenge.code_hash, expected):
        session.flush()
        raise InvalidCode("this code is invalid or has expired")

    challenge.consumed_at = now
    session.flush()
    channel: Channel = "sms" if challenge.channel == "sms" else "email"
    return VerifiedIdentity(channel=channel, destination=challenge.destination)
