from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from packages.core.db import session_scope
from packages.core.relief.models import MclrRate

TEST_DATE = date(1999, 1, 1)


def _cleanup() -> None:
    with session_scope() as session:
        session.execute(delete(MclrRate).where(MclrRate.effective_from == TEST_DATE))


def test_mclr_rate_roundtrip() -> None:
    try:
        with session_scope() as session:
            session.add(
                MclrRate(
                    effective_from=TEST_DATE,
                    annual_rate=Decimal("0.1000"),
                    source="SBI highest MCLR",
                )
            )
        with session_scope() as session:
            row = session.get(MclrRate, TEST_DATE)
            assert row is not None
            assert row.annual_rate == Decimal("0.1000")
    finally:
        _cleanup()


def test_rate_entered_as_a_percentage_is_rejected() -> None:
    try:
        with (
            pytest.raises(IntegrityError, match="rate_is_fraction"),
            session_scope() as session,
        ):
            session.add(
                MclrRate(effective_from=TEST_DATE, annual_rate=Decimal("10.00"), source="typo")
            )
    finally:
        _cleanup()
