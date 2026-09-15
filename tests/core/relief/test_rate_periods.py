from datetime import date
from decimal import Decimal
from itertools import pairwise

import pytest

from packages.core.relief.rate_periods import (
    RateChange,
    RatePeriod,
    split_into_rate_periods,
)

RATES = [
    RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000")),
    RateChange(effective_from=date(2021, 7, 1), mclr=Decimal("0.1100")),
]
SPREAD = Decimal("0.02")


def test_single_period_when_no_rate_change_in_span() -> None:
    periods = split_into_rate_periods(date(2021, 1, 1), date(2021, 7, 1), RATES, SPREAD)
    assert periods == [RatePeriod(date(2021, 1, 1), date(2021, 7, 1), Decimal("0.1200"))]


def test_splits_at_rate_change() -> None:
    periods = split_into_rate_periods(date(2021, 1, 1), date(2022, 1, 1), RATES, SPREAD)
    assert periods == [
        RatePeriod(date(2021, 1, 1), date(2021, 7, 1), Decimal("0.1200")),
        RatePeriod(date(2021, 7, 1), date(2022, 1, 1), Decimal("0.1300")),
    ]


def test_periods_are_contiguous_and_cover_the_span() -> None:
    periods = split_into_rate_periods(date(2021, 1, 1), date(2022, 1, 1), RATES, SPREAD)
    assert periods[0].start == date(2021, 1, 1)
    assert periods[-1].end == date(2022, 1, 1)
    for earlier, later in pairwise(periods):
        assert earlier.end == later.start


def test_empty_span_returns_no_periods() -> None:
    assert split_into_rate_periods(date(2021, 1, 1), date(2021, 1, 1), RATES, SPREAD) == []


def test_end_before_start_raises() -> None:
    with pytest.raises(ValueError, match="end must not precede start"):
        split_into_rate_periods(date(2021, 6, 1), date(2021, 1, 1), RATES, SPREAD)


def test_span_starting_before_first_known_rate_raises() -> None:
    with pytest.raises(ValueError, match="no MCLR rate known"):
        split_into_rate_periods(date(2019, 1, 1), date(2020, 6, 1), RATES, SPREAD)
