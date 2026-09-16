import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.accounts.otp import Channel


def get_or_create_user(session: Session, *, channel: Channel, destination: str) -> User:
    """Return the account for a verified, normalised identity, creating it if new."""
    column = User.phone_e164 if channel == "sms" else User.email
    existing = session.scalar(select(User).where(column == destination))
    if existing is not None:
        return existing

    user = User(
        id=uuid.uuid4(),
        phone_e164=destination if channel == "sms" else None,
        email=destination if channel == "email" else None,
    )
    try:
        with session.begin_nested():
            session.add(user)
    except IntegrityError:
        # Another request created the same account between our check and insert.
        raced = session.scalar(select(User).where(column == destination))
        if raced is None:
            raise
        return raced
    return user
