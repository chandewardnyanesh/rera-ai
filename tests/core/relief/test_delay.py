import dataclasses
from datetime import date, datetime

import pytest

from packages.core.relief.delay import DelayStatus, add_months, compute_delay


def test_delay_measured_from_promised_date_plus_grace() -> None:
    result = compute_delay(
        promised_date=date(2020, 12, 31),
        grace_period_months=6,
        possession_given_on=None,
        as_of=date(2022, 6, 30),
    )
    assert result.status is DelayStatus.DELAYED
    assert result.effective_due_date == date(2021, 6, 30)
    assert result.delay_days == 365


def test_no_delay_before_effective_due_date() -> None:
    result = compute_delay(
        promised_date=date(2025, 12, 31),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2024, 1, 1),
    )
    assert result.status is DelayStatus.NOT_YET_DUE
    assert result.delay_days == 0


def test_possession_given_late_measures_to_handover() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2022, 1, 1),
        as_of=date(2024, 1, 1),
    )
    assert result.status is DelayStatus.DELIVERED_LATE
    assert result.delay_days == 365


def test_possession_given_on_time() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2020, 12, 1),
        as_of=date(2024, 1, 1),
    )
    assert result.status is DelayStatus.DELIVERED_ON_TIME
    assert result.delay_days == 0


def test_grace_period_month_arithmetic_clamps_to_month_end() -> None:
    result = compute_delay(
        promised_date=date(2020, 8, 31),
        grace_period_months=6,
        possession_given_on=None,
        as_of=date(2021, 3, 1),
    )
    assert result.effective_due_date == date(2021, 2, 28)


def test_negative_grace_period_raises() -> None:
    with pytest.raises(ValueError, match="grace period must not be negative"):
        compute_delay(
            promised_date=date(2021, 1, 1),
            grace_period_months=-1,
            possession_given_on=None,
            as_of=date(2022, 1, 1),
        )


# --- Controller additions ---


def test_possession_on_the_effective_due_date_is_on_time() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2021, 1, 1),
        as_of=date(2022, 1, 1),
    )
    assert result.status is DelayStatus.DELIVERED_ON_TIME
    assert result.delay_days == 0


def test_possession_one_day_after_due_date_is_one_day_late() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2021, 1, 2),
        as_of=date(2022, 1, 1),
    )
    assert result.status is DelayStatus.DELIVERED_LATE
    assert result.delay_days == 1


def test_as_of_on_the_due_date_is_not_yet_due() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2021, 1, 1),
    )
    assert result.status is DelayStatus.NOT_YET_DUE
    assert result.delay_days == 0

    result_next_day = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2021, 1, 2),
    )
    assert result_next_day.status is DelayStatus.DELAYED
    assert result_next_day.delay_days == 1


def test_leap_day_grace_clamps() -> None:
    result = compute_delay(
        promised_date=date(2019, 8, 31),
        grace_period_months=6,
        possession_given_on=None,
        as_of=date(2020, 3, 1),
    )
    assert result.effective_due_date == date(2020, 2, 29)


def test_add_months_zero_is_identity() -> None:
    assert add_months(date(2021, 5, 17), 0) == date(2021, 5, 17)


def test_add_months_crosses_year_boundary() -> None:
    assert add_months(date(2020, 11, 30), 3) == date(2021, 2, 28)


def test_bool_grace_period_is_rejected() -> None:
    with pytest.raises(TypeError, match="grace_period_months must be an int"):
        compute_delay(
            promised_date=date(2021, 1, 1),
            grace_period_months=True,
            possession_given_on=None,
            as_of=date(2022, 1, 1),
        )


def test_datetime_promised_date_is_rejected() -> None:
    with pytest.raises(TypeError, match="must be a datetime.date"):
        compute_delay(
            promised_date=datetime(2021, 1, 1),
            grace_period_months=0,
            possession_given_on=None,
            as_of=date(2022, 1, 1),
        )


def test_implausible_grace_period_is_rejected() -> None:
    with pytest.raises(ValueError, match="implausible grace period"):
        compute_delay(
            promised_date=date(2021, 1, 1),
            grace_period_months=121,
            possession_given_on=None,
            as_of=date(2022, 1, 1),
        )


def test_measured_to_reports_the_date_delay_was_measured_to() -> None:
    delayed = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2022, 1, 1),
    )
    assert delayed.measured_to == date(2022, 1, 1)

    delivered_late = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2022, 1, 1),
        as_of=date(2024, 1, 1),
    )
    assert delivered_late.measured_to == date(2022, 1, 1)


def test_delay_result_is_immutable() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2022, 1, 1),
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.delay_days = 999  # type: ignore[misc]


def test_possession_after_as_of_is_rejected() -> None:
    with pytest.raises(ValueError, match="possession_given_on is after as_of"):
        compute_delay(
            promised_date=date(2021, 1, 1),
            grace_period_months=0,
            possession_given_on=date(2022, 1, 2),
            as_of=date(2022, 1, 1),
        )


def test_has_claim_is_true_only_when_late() -> None:
    delayed = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2022, 1, 1),
    )
    assert delayed.status is DelayStatus.DELAYED
    assert delayed.has_claim is True

    delivered_late = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2021, 1, 2),
        as_of=date(2022, 1, 1),
    )
    assert delivered_late.status is DelayStatus.DELIVERED_LATE
    assert delivered_late.has_claim is True

    not_yet_due = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2021, 1, 1),
    )
    assert not_yet_due.status is DelayStatus.NOT_YET_DUE
    assert not_yet_due.has_claim is False

    delivered_on_time = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2021, 1, 1),
        as_of=date(2022, 1, 1),
    )
    assert delivered_on_time.status is DelayStatus.DELIVERED_ON_TIME
    assert delivered_on_time.has_claim is False


def test_maximum_grace_period_is_accepted() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=120,
        possession_given_on=None,
        as_of=date(2022, 1, 1),
    )
    assert result.effective_due_date == date(2031, 1, 1)


def test_one_day_before_due_date_is_not_yet_due() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2020, 12, 31),
    )
    assert result.status is DelayStatus.NOT_YET_DUE
    assert result.delay_days == 0


def test_possession_one_day_before_due_date_is_on_time() -> None:
    result = compute_delay(
        promised_date=date(2021, 1, 1),
        grace_period_months=0,
        possession_given_on=date(2020, 12, 31),
        as_of=date(2022, 1, 1),
    )
    assert result.status is DelayStatus.DELIVERED_ON_TIME
    assert result.delay_days == 0


def test_delay_days_counts_a_leap_day() -> None:
    result = compute_delay(
        promised_date=date(2020, 1, 31),
        grace_period_months=0,
        possession_given_on=None,
        as_of=date(2020, 3, 1),
    )
    assert result.status is DelayStatus.DELAYED
    assert result.delay_days == 30
