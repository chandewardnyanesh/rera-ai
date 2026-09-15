from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from packages.core.db import session_scope
from packages.core.relief.models import MclrRate

TEST_DATE = date(1999, 1, 1)
TEST_DATE_2 = date(1999, 1, 2)


def _cleanup() -> None:
    with session_scope() as session:
        session.execute(
            delete(MclrRate).where(MclrRate.effective_from.in_([TEST_DATE, TEST_DATE_2]))
        )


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
            assert row.recorded_at is not None
            assert row.recorded_at.tzinfo is not None
    finally:
        _cleanup()


def test_rate_entered_as_a_percentage_is_rejected() -> None:
    try:
        with (
            pytest.raises(IntegrityError, match="rate_is_plausible_fraction"),
            session_scope() as session,
        ):
            session.add(
                MclrRate(effective_from=TEST_DATE, annual_rate=Decimal("10.00"), source="typo")
            )
    finally:
        _cleanup()


def test_misplaced_decimal_point_is_rejected() -> None:
    try:
        with (
            pytest.raises(IntegrityError, match="rate_is_plausible_fraction"),
            session_scope() as session,
        ):
            session.add(
                MclrRate(effective_from=TEST_DATE, annual_rate=Decimal("0.885"), source="typo")
            )
    finally:
        _cleanup()


def test_boundary_rates_are_accepted() -> None:
    try:
        with session_scope() as session:
            session.add(
                MclrRate(
                    effective_from=TEST_DATE,
                    annual_rate=Decimal("0.01"),
                    source="SBI highest MCLR",
                )
            )
            session.add(
                MclrRate(
                    effective_from=TEST_DATE_2,
                    annual_rate=Decimal("0.30"),
                    source="SBI highest MCLR",
                )
            )
        with session_scope() as session:
            low = session.get(MclrRate, TEST_DATE)
            high = session.get(MclrRate, TEST_DATE_2)
            assert low is not None
            assert high is not None
            assert low.annual_rate == Decimal("0.0100")
            assert high.annual_rate == Decimal("0.3000")
    finally:
        _cleanup()
