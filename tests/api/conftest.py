from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from apps.api.deps import get_otp_sender, get_rate_changes, get_session
from apps.api.main import app
from packages.core.accounts.otp import Channel
from packages.core.relief.rate_periods import RateChange

FLAT_RATES = (RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000")),)


@pytest.fixture(autouse=True)
def seeded_rates() -> Iterator[list[RateChange]]:
    """API tests see a known rate history. Mutate the list to vary it."""
    rates = list(FLAT_RATES)
    app.dependency_overrides[get_rate_changes] = lambda: rates
    yield rates
    app.dependency_overrides.pop(get_rate_changes, None)


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[Channel, str, str]] = []

    def send(self, channel: Channel, destination: str, code: str) -> None:
        self.sent.append((channel, destination, code))

    @property
    def last_code(self) -> str:
        return self.sent[-1][2]


@pytest.fixture
def api_session(db_session: Session) -> Iterator[Session]:
    """Route handlers share the rolled-back test session.

    Like the real `get_session`, the override rolls back when the route raises,
    so a route that forgets to commit before raising loses its work here too.
    With the savepoint-mode `db_session`, `rollback()` discards only work done
    since the last `commit()`.
    """

    def _override() -> Iterator[Session]:
        try:
            yield db_session
        except Exception:
            db_session.rollback()
            raise

    app.dependency_overrides[get_session] = _override
    yield db_session
    app.dependency_overrides.pop(get_session, None)


@pytest.fixture
def otp_outbox() -> Iterator[RecordingSender]:
    sender = RecordingSender()
    app.dependency_overrides[get_otp_sender] = lambda: sender
    yield sender
    app.dependency_overrides.pop(get_otp_sender, None)
