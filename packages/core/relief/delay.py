"""Possession delay computation for MahaRERA s.18 delay-interest claims."""

import calendar
from dataclasses import dataclass
from datetime import date
from enum import Enum

MAX_GRACE_PERIOD_MONTHS = 120


class DelayStatus(Enum):
    NOT_YET_DUE = "not_yet_due"
    DELAYED = "delayed"
    DELIVERED_LATE = "delivered_late"
    DELIVERED_ON_TIME = "delivered_on_time"


@dataclass(frozen=True)
class DelayResult:
    status: DelayStatus
    effective_due_date: date
    delay_days: int
    measured_to: date

    @property
    def has_claim(self) -> bool:
        """True when possession is late — the precondition for a s.18 claim."""
        return self.status in (DelayStatus.DELAYED, DelayStatus.DELIVERED_LATE)


def add_months(anchor: date, months: int) -> date:
    """Add calendar months, clamping to the last valid day of the target month.

    E.g. 31 August + 6 months lands on the last day of February (28th or
    29th, depending on the leap year), not on an invalid 31 February.

    Each call clamps independently, so repeated application drifts: 31
    January + 1 month + 1 month (28 Feb, then 28 Mar) is not the same date
    as 31 January + 2 months (31 March). Callers who want N months from a
    single anchor must call this once with N, not chain N calls of +1.
    """
    total = anchor.month - 1 + months
    year = anchor.year + total // 12
    month = total % 12 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def compute_delay(
    *,
    promised_date: date,
    grace_period_months: int,
    possession_given_on: date | None,
    as_of: date,
) -> DelayResult:
    """Determine whether possession is late, and by how many days.

    Possession, once given, determines the outcome: when
    `possession_given_on` is provided, delay is measured against that
    handover date and `as_of` plays no further role in the computation. It
    is only used, as an assessment date, when possession has not yet been
    given. Because of this, a handover date later than the assessment date
    would silently be treated as if `as_of` were irrelevant — so callers
    must not pass a `possession_given_on` later than `as_of`; doing so is
    rejected outright (see Raises below) rather than resolved by picking a
    "correct" earlier of the two.

    Legal-computation assumptions (confirm with counsel before relying on
    this for a filing):

    - The grace period is added as whole calendar months to `promised_date`
      to get the `effective_due_date`, clamped to the last valid day of the
      target month (so 31 August + 6 months lands on 28 or 29 February,
      depending on the leap year).
    - Possession delivered on the effective due date itself counts as on
      time — the window for timely delivery is inclusive of the due date.
    - Delay is counted in whole days from the effective due date
      (exclusive) to the earlier of handover (`possession_given_on`) or
      the assessment date (`as_of`).
    - Force-majeure or COVID-related extensions granted by the authority
      are NOT modelled here. Any such extension must be applied by the
      caller, by adjusting `grace_period_months` or `promised_date` before
      calling this function.

    These assumptions must be confirmed by counsel before launch.

    Composing with interest: `compute_interest` (in
    `packages/core/relief/interest.py`) needs `accrue_from` and `until`.
    For the stay-in-project remedy, pass
    `accrue_from=result.effective_due_date` and `until=result.measured_to`.
    For the withdrawal remedy, pass `accrue_from=None` and the same
    `until=result.measured_to`.

    Raises:
        TypeError: if `promised_date` or `as_of` is not exactly a
            `datetime.date`; if `possession_given_on` is not `None` and not
            exactly a `datetime.date`; if `grace_period_months` is not
            exactly an `int` (a `bool` is rejected, even though
            `isinstance(True, int)` is `True`).
        ValueError: if `grace_period_months` is negative; if
            `grace_period_months` exceeds `MAX_GRACE_PERIOD_MONTHS` (an
            implausible grace period, likely a data-entry error); if
            `possession_given_on` is not `None` and is after `as_of`.
    """
    if type(promised_date) is not date:
        raise TypeError(f"promised_date must be a datetime.date, got {type(promised_date)!r}")
    if type(as_of) is not date:
        raise TypeError(f"as_of must be a datetime.date, got {type(as_of)!r}")
    if possession_given_on is not None and type(possession_given_on) is not date:
        raise TypeError(
            f"possession_given_on must be a datetime.date, got {type(possession_given_on)!r}"
        )
    if type(grace_period_months) is not int:
        raise TypeError(f"grace_period_months must be an int, got {type(grace_period_months)!r}")
    if grace_period_months < 0:
        raise ValueError("grace period must not be negative")
    if grace_period_months > MAX_GRACE_PERIOD_MONTHS:
        raise ValueError(
            f"implausible grace period: {grace_period_months} months "
            f"exceeds maximum of {MAX_GRACE_PERIOD_MONTHS}"
        )
    if possession_given_on is not None and possession_given_on > as_of:
        raise ValueError("possession_given_on is after as_of")

    due = add_months(promised_date, grace_period_months)

    if possession_given_on is not None:
        if possession_given_on <= due:
            return DelayResult(DelayStatus.DELIVERED_ON_TIME, due, 0, possession_given_on)
        return DelayResult(
            DelayStatus.DELIVERED_LATE,
            due,
            (possession_given_on - due).days,
            possession_given_on,
        )

    if as_of <= due:
        return DelayResult(DelayStatus.NOT_YET_DUE, due, 0, as_of)
    return DelayResult(DelayStatus.DELAYED, due, (as_of - due).days, as_of)
