import dataclasses
from datetime import date, datetime
from decimal import Decimal

import pytest

from packages.core.relief.interest import Tranche, compute_interest
from packages.core.relief.rate_periods import RateChange

FLAT = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000"))]
STEPPED = [
    RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000")),
    RateChange(effective_from=date(2021, 7, 1), mclr=Decimal("0.1100")),
]
SPREAD = Decimal("0.02")


def test_single_tranche_flat_rate_full_year() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000"))],
        until=date(2022, 1, 1),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.total_interest == Decimal("120000.00")
    assert result.total_principal == Decimal("1000000")


def test_single_tranche_across_rate_change() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000"))],
        until=date(2022, 1, 1),
        rates=STEPPED,
        spread=SPREAD,
    )
    assert result.total_interest == Decimal("125041.10")


def test_working_shows_every_rate_period() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000"))],
        until=date(2022, 1, 1),
        rates=STEPPED,
        spread=SPREAD,
    )
    assert len(result.lines) == 2
    assert result.lines[0].days == 181
    assert result.lines[0].annual_rate == Decimal("0.1200")
    assert result.lines[0].interest == Decimal("59506.85")
    assert result.lines[1].days == 184
    assert result.lines[1].annual_rate == Decimal("0.1300")
    assert result.lines[1].interest == Decimal("65534.25")


def test_multiple_tranches_sum() -> None:
    result = compute_interest(
        tranches=[
            Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000")),
            Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000")),
        ],
        until=date(2022, 1, 1),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.total_interest == Decimal("240000.00")
    assert result.total_principal == Decimal("2000000")


def test_tranche_paid_after_cutoff_accrues_nothing() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2023, 1, 1), amount=Decimal("500000"))],
        until=date(2022, 1, 1),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.total_interest == Decimal("0.00")
    assert result.lines == ()


def test_negative_amount_raises() -> None:
    with pytest.raises(ValueError, match="tranche amount must be positive"):
        compute_interest(
            tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("-1"))],
            until=date(2022, 1, 1),
            rates=FLAT,
            spread=SPREAD,
        )


# --- Controller-added tests ---


def test_multiple_tranches_on_different_dates_across_a_rate_change() -> None:
    result = compute_interest(
        tranches=[
            Tranche(paid_on=date(2021, 1, 1), amount=Decimal("500000")),
            Tranche(paid_on=date(2021, 10, 1), amount=Decimal("300000")),
        ],
        until=date(2022, 1, 1),
        rates=STEPPED,
        spread=SPREAD,
    )
    assert len(result.lines) == 3

    # Tranche 1, period A: 2021-01-01 to 2021-07-01 at 12%
    assert result.lines[0].paid_on == date(2021, 1, 1)
    assert result.lines[0].days == 181
    assert result.lines[0].annual_rate == Decimal("0.1200")
    assert result.lines[0].interest == Decimal("29753.42")

    # Tranche 1, period B: 2021-07-01 to 2022-01-01 at 13%
    assert result.lines[1].paid_on == date(2021, 1, 1)
    assert result.lines[1].days == 184
    assert result.lines[1].annual_rate == Decimal("0.1300")
    assert result.lines[1].interest == Decimal("32767.12")

    # Tranche 2: 2021-10-01 to 2022-01-01 at 13% (single period, after the rate change)
    assert result.lines[2].paid_on == date(2021, 10, 1)
    assert result.lines[2].days == 92
    assert result.lines[2].annual_rate == Decimal("0.1300")
    assert result.lines[2].interest == Decimal("9830.14")

    assert result.total_interest == Decimal("72350.68")
    assert result.total_principal == Decimal("800000")


def test_leap_year_uses_365_day_basis() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2024, 1, 1), amount=Decimal("1000000"))],
        until=date(2025, 1, 1),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.lines[0].days == 366
    assert result.total_interest == Decimal("120328.77")


def test_working_lines_sum_exactly_to_total() -> None:
    result = compute_interest(
        tranches=[
            Tranche(paid_on=date(2021, 1, 1), amount=Decimal("500000")),
            Tranche(paid_on=date(2021, 10, 1), amount=Decimal("300000")),
        ],
        until=date(2022, 1, 1),
        rates=STEPPED,
        spread=SPREAD,
    )
    assert sum((line.interest for line in result.lines), Decimal("0")) == result.total_interest


def test_lines_are_immutable() -> None:
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000"))],
        until=date(2022, 1, 1),
        rates=FLAT,
        spread=SPREAD,
    )
    assert isinstance(result.lines, tuple)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.total_interest = Decimal("0")  # type: ignore[misc]


def test_float_amount_is_rejected() -> None:
    with pytest.raises(TypeError, match="amount must be a Decimal"):
        compute_interest(
            tranches=[Tranche(paid_on=date(2021, 1, 1), amount=1000000.0)],  # type: ignore[arg-type]
            until=date(2022, 1, 1),
            rates=FLAT,
            spread=SPREAD,
        )


def test_datetime_until_is_rejected() -> None:
    with pytest.raises(TypeError, match="until must be a datetime.date"):
        compute_interest(
            tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1000000"))],
            until=datetime(2022, 1, 1),  # type: ignore[arg-type]
            rates=FLAT,
            spread=SPREAD,
        )


def test_datetime_paid_on_after_cutoff_is_rejected() -> None:
    with pytest.raises(TypeError, match="paid_on must be a datetime.date"):
        compute_interest(
            tranches=[Tranche(paid_on=datetime(2023, 1, 1), amount=Decimal("500000"))],  # type: ignore[arg-type]
            until=date(2022, 1, 1),
            rates=FLAT,
            spread=SPREAD,
        )


def test_empty_tranches_are_rejected() -> None:
    with pytest.raises(ValueError, match="at least one tranche"):
        compute_interest(
            tranches=[],
            until=date(2022, 1, 1),
            rates=FLAT,
            spread=SPREAD,
        )


def test_rounding_is_half_up_to_the_paisa() -> None:
    rates = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.0800"))]
    result = compute_interest(
        tranches=[Tranche(paid_on=date(2021, 1, 1), amount=Decimal("1.25"))],
        until=date(2021, 3, 15),  # 73 days after 2021-01-01
        rates=rates,
        spread=Decimal("0.02"),
    )
    assert result.lines[0].days == 73
    assert result.lines[0].annual_rate == Decimal("0.1000")
    # 1.25 * 0.10 * 73/365 = 0.025 exactly -> half-up rounds to 0.03
    assert result.lines[0].interest == Decimal("0.03")
