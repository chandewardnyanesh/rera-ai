from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise

MCLR_MIN = Decimal("0.01")
MCLR_MAX = Decimal("0.30")
SPREAD_MIN = Decimal("0")
SPREAD_MAX = Decimal("0.10")


@dataclass(frozen=True)
class RateChange:
    """An MCLR value in force from `effective_from` until the next change."""

    effective_from: date
    mclr: Decimal


@dataclass(frozen=True)
class RatePeriod:
    """Half-open interval [start, end) carrying one applicable annual rate."""

    start: date
    end: date
    annual_rate: Decimal

    @property
    def days(self) -> int:
        return (self.end - self.start).days


def validate_spread(spread: Decimal) -> None:
    """Validate that `spread` is a `Decimal` within the plausible range.

    Raises:
        TypeError: if `spread` is not a `Decimal`.
        ValueError: if `spread` is outside `[SPREAD_MIN, SPREAD_MAX]`.
    """
    if not isinstance(spread, Decimal):
        raise TypeError(f"spread must be a Decimal, got {type(spread)!r}")
    if not (SPREAD_MIN <= spread <= SPREAD_MAX):
        raise ValueError(f"spread {spread} is outside plausible range [{SPREAD_MIN}, {SPREAD_MAX}]")


def validate_rate_changes(rates: Sequence[RateChange]) -> None:
    """Validate each `RateChange`'s types/range and reject duplicate dates.

    Does not check for an empty sequence — callers decide what an empty
    list of rates means for their span.

    Raises:
        TypeError: if any `RateChange.effective_from` is not exactly a
            `datetime.date`; if any `RateChange.mclr` is not a `Decimal`.
        ValueError: if any `RateChange.mclr` is outside
            `[MCLR_MIN, MCLR_MAX]`; if `rates` contains two entries with the
            same `effective_from` (an ambiguous, contradictory rate).
    """
    for rate in rates:
        if type(rate.effective_from) is not date:
            raise TypeError(
                f"RateChange.effective_from must be a datetime.date, "
                f"got {type(rate.effective_from)!r}"
            )
        if not isinstance(rate.mclr, Decimal):
            raise TypeError(f"RateChange.mclr must be a Decimal, got {type(rate.mclr)!r}")
        if not (MCLR_MIN <= rate.mclr <= MCLR_MAX):
            raise ValueError(
                f"mclr {rate.mclr} is outside plausible range [{MCLR_MIN}, {MCLR_MAX}]"
            )

    ordered = sorted(rates, key=lambda r: r.effective_from)
    for earlier, later in pairwise(ordered):
        if earlier.effective_from == later.effective_from:
            raise ValueError(f"duplicate MCLR rate for {earlier.effective_from.isoformat()}")


def split_into_rate_periods(
    start: date,
    end: date,
    rates: Sequence[RateChange],
    spread: Decimal,
) -> list[RatePeriod]:
    """Split [start, end) into contiguous periods, each carrying one annual rate.

    The span is half-open: `start` is included, `end` is not. Returned periods
    are contiguous, in chronological order, and cover the span exactly (the
    first period's `start` equals `start`, the last period's `end` equals
    `end`, and each period's `end` equals the next period's `start`).

    Each period's `annual_rate` is `RateChange.mclr + spread` — a fraction
    (e.g. `Decimal("0.1200")` for 12% per annum) that already includes the
    spread; it is not a bare MCLR value. (`RateChange.mclr` corresponds to
    `MclrRate.annual_rate` in the database.)

    A `RateChange` applies from its `effective_from` date (inclusive) until
    the `effective_from` of the next chronologically later `RateChange`
    (exclusive) — i.e. the change exactly at a period's start uses the new
    rate, and a change exactly at a period's end belongs to the next period,
    not this one.

    An empty span (`start == end`) always returns `[]`, even if `rates` is
    empty or invalid.

    Raises:
        TypeError: if `start` or `end` is not exactly a `datetime.date`
            (a `datetime` is rejected, since it is a `date` subclass but
            carries sub-day precision this function does not support); if
            `spread` is not a `Decimal`; if any `RateChange.effective_from`
            is not exactly a `datetime.date`; if any `RateChange.mclr` is
            not a `Decimal`.
        ValueError: if `end` precedes `start`; if `spread` is outside
            `[SPREAD_MIN, SPREAD_MAX]`; if any `RateChange.mclr` is outside
            `[MCLR_MIN, MCLR_MAX]`; if `rates` contains two entries with the
            same `effective_from` (an ambiguous, contradictory rate); if
            `rates` is empty; if `start` precedes the earliest known rate.
    """
    if type(start) is not date:
        raise TypeError(f"start must be a datetime.date, got {type(start)!r}")
    if type(end) is not date:
        raise TypeError(f"end must be a datetime.date, got {type(end)!r}")

    validate_spread(spread)

    if end < start:
        raise ValueError("end must not precede start")
    if start == end:
        return []
    if not rates:
        raise ValueError("no MCLR rate known for the requested span")

    validate_rate_changes(rates)

    ordered = sorted(rates, key=lambda r: r.effective_from)

    if start < ordered[0].effective_from:
        raise ValueError(
            f"no MCLR rate known on {start.isoformat()}; "
            f"earliest known is {ordered[0].effective_from.isoformat()}"
        )

    boundaries = [start]
    boundaries.extend(r.effective_from for r in ordered if start < r.effective_from < end)
    boundaries.append(end)

    periods: list[RatePeriod] = []
    for period_start, period_end in pairwise(boundaries):
        if period_start >= period_end:
            raise AssertionError("internal error: empty rate period")
        applicable = max(
            (r for r in ordered if r.effective_from <= period_start),
            key=lambda r: r.effective_from,
        )
        periods.append(RatePeriod(period_start, period_end, applicable.mclr + spread))
    return periods
