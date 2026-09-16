from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.core.db import engine
from packages.core.relief.models import MclrRate

PROBE_DATE = date(1990, 1, 1)


def _count_from_another_connection() -> int:
    with engine.connect() as connection:
        return (
            connection.scalar(
                select(func.count())
                .select_from(MclrRate)
                .where(MclrRate.effective_from == PROBE_DATE)
            )
            or 0
        )


def test_committed_work_is_visible_inside_the_fixture(db_session: Session) -> None:
    db_session.add(
        MclrRate(effective_from=PROBE_DATE, annual_rate=Decimal("0.0900"), source="probe")
    )
    db_session.commit()
    assert db_session.get(MclrRate, PROBE_DATE) is not None


def test_committed_work_is_invisible_outside_the_fixture(db_session: Session) -> None:
    db_session.add(
        MclrRate(effective_from=PROBE_DATE, annual_rate=Decimal("0.0900"), source="probe")
    )
    db_session.commit()
    assert _count_from_another_connection() == 0
