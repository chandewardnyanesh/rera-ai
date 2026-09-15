from datetime import date, datetime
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


def test_duplicate_rate_dates_are_rejected() -> None:
    rates = [
        *RATES,
        RateChange(effective_from=date(2021, 7, 1), mclr=Decimal("0.1150")),
    ]
    with pytest.raises(ValueError, match="duplicate MCLR rate for 2021-07-01"):
        split_into_rate_periods(date(2021, 1, 1), date(2022, 1, 1), rates, SPREAD)


def test_unsorted_rates_give_the_same_periods() -> None:
    reversed_rates = list(reversed(RATES))
    periods = split_into_rate_periods(date(2021, 1, 1), date(2022, 1, 1), reversed_rates, SPREAD)
    assert periods == split_into_rate_periods(date(2021, 1, 1), date(2022, 1, 1), RATES, SPREAD)


def test_rate_change_exactly_at_start_uses_the_new_rate() -> None:
    periods = split_into_rate_periods(date(2021, 7, 1), date(2022, 1, 1), RATES, SPREAD)
    assert periods == [RatePeriod(date(2021, 7, 1), date(2022, 1, 1), Decimal("0.1300"))]


def test_rate_change_exactly_at_end_is_not_a_period() -> None:
    periods = split_into_rate_periods(date(2021, 1, 1), date(2021, 7, 1), RATES, SPREAD)
    assert periods == [RatePeriod(date(2021, 1, 1), date(2021, 7, 1), Decimal("0.1200"))]


def test_three_changes_in_span() -> None:
    rates = [
        *RATES,
        RateChange(effective_from=date(2021, 4, 1), mclr=Decimal("0.1050")),
        RateChange(effective_from=date(2021, 10, 1), mclr=Decimal("0.1150")),
    ]
    periods = split_into_rate_periods(date(2021, 1, 1), date(2022, 1, 1), rates, SPREAD)
    assert periods == [
        RatePeriod(date(2021, 1, 1), date(2021, 4, 1), Decimal("0.1200")),
        RatePeriod(date(2021, 4, 1), date(2021, 7, 1), Decimal("0.1250")),
        RatePeriod(date(2021, 7, 1), date(2021, 10, 1), Decimal("0.1300")),
        RatePeriod(date(2021, 10, 1), date(2022, 1, 1), Decimal("0.1350")),
    ]
    assert sum(p.days for p in periods) == 365


def test_float_spread_is_rejected() -> None:
    with pytest.raises(TypeError, match="spread must be a Decimal"):
        split_into_rate_periods(date(2021, 1, 1), date(2021, 7, 1), RATES, 0.02)


def test_whole_number_percentage_spread_is_rejected() -> None:
    with pytest.raises(ValueError, match="outside plausible range"):
        split_into_rate_periods(date(2021, 1, 1), date(2021, 7, 1), RATES, Decimal("2"))


def test_float_mclr_is_rejected() -> None:
    rates = [RateChange(effective_from=date(2020, 1, 1), mclr=0.10)]
    with pytest.raises(TypeError, match="mclr must be a Decimal"):
        split_into_rate_periods(date(2021, 1, 1), date(2021, 7, 1), rates, SPREAD)


def test_implausible_mclr_is_rejected() -> None:
    rates = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.885"))]
    with pytest.raises(ValueError, match="outside plausible range"):
        split_into_rate_periods(date(2021, 1, 1), date(2021, 7, 1), rates, SPREAD)


def test_datetime_bounds_are_rejected() -> None:
    with pytest.raises(TypeError, match="must be a datetime.date"):
        split_into_rate_periods(datetime(2021, 1, 1), date(2021, 7, 1), RATES, SPREAD)


def test_empty_rate_list_with_empty_span_returns_nothing() -> None:
    assert split_into_rate_periods(date(2021, 1, 1), date(2021, 1, 1), [], SPREAD) == []


def test_empty_rate_list_with_non_empty_span_raises() -> None:
    with pytest.raises(ValueError, match="no MCLR rate known"):
        split_into_rate_periods(date(2021, 1, 1), date(2021, 7, 1), [], SPREAD)
