"""Per-tranche interest calculator for s.18 MahaRERA delay-interest claims.

# Assumptions above must be confirmed by counsel before launch.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from packages.core.relief.rate_periods import RateChange, split_into_rate_periods

DAY_COUNT_BASIS = Decimal("365")
PAISA = Decimal("0.01")


@dataclass(frozen=True)
class Tranche:
    paid_on: date
    amount: Decimal


@dataclass(frozen=True)
class InterestLine:
    """One tranche's accrual across one rate period — an annexable working."""

    paid_on: date
    principal: Decimal
    start: date
    end: date
    days: int
    annual_rate: Decimal
    interest: Decimal


@dataclass(frozen=True)
class InterestComputation:
    total_principal: Decimal
    total_interest: Decimal
    until: date
    lines: tuple[InterestLine, ...] = field(default_factory=tuple)


def _round(value: Decimal) -> Decimal:
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def compute_interest(
    *,
    tranches: Sequence[Tranche],
    until: date,
    rates: Sequence[RateChange],
    spread: Decimal,
) -> InterestComputation:
    """Compute s.18 delay interest, tranche by tranche, with a full working.

    Legal-computation assumptions (confirm with counsel before relying on
    this for a filing):

    - Simple (non-compounding) interest — no interest-on-interest.
    - Each tranche accrues from its own `paid_on` date (inclusive) to
      `until` (exclusive); a tranche paid on or after `until` accrues
      nothing, but its amount still counts toward `total_principal`.
    - Actual/365 fixed day-count: the day count in the numerator is the
      actual number of calendar days in the period, but the denominator is
      always 365 — including in leap years (no 366-day adjustment).
    - Each working line is `principal * annual_rate * days / 365`, rounded
      half-up to the nearest paisa; `total_interest` is the sum of the
      already-rounded lines (not a re-rounding of the unrounded total), so
      the annexed working adds up exactly to the figure pleaded.

    Raises:
        TypeError: if `until` is not exactly a `datetime.date`; if any
            `Tranche.paid_on` is not exactly a `datetime.date`; if any
            `Tranche.amount` is not a `Decimal`.
        ValueError: if `tranches` is empty; if any tranche amount is not
            positive; propagated from `split_into_rate_periods` for
            invalid rates/spread/span.
    """
    if type(until) is not date:
        raise TypeError(f"until must be a datetime.date, got {type(until)!r}")

    if not tranches:
        raise ValueError("at least one tranche is required")

    for tranche in tranches:
        if type(tranche.paid_on) is not date:
            raise TypeError(f"paid_on must be a datetime.date, got {type(tranche.paid_on)!r}")
        if not isinstance(tranche.amount, Decimal):
            raise TypeError(f"amount must be a Decimal, got {type(tranche.amount)!r}")
        if tranche.amount <= 0:
            raise ValueError("tranche amount must be positive")

    lines: list[InterestLine] = []
    for tranche in tranches:
        if tranche.paid_on >= until:
            continue
        for period in split_into_rate_periods(tranche.paid_on, until, rates, spread):
            interest = _round(
                tranche.amount * period.annual_rate * Decimal(period.days) / DAY_COUNT_BASIS
            )
            lines.append(
                InterestLine(
                    paid_on=tranche.paid_on,
                    principal=tranche.amount,
                    start=period.start,
                    end=period.end,
                    days=period.days,
                    annual_rate=period.annual_rate,
                    interest=interest,
                )
            )

    return InterestComputation(
        total_principal=sum((t.amount for t in tranches), Decimal("0")),
        total_interest=_round(sum((line.interest for line in lines), Decimal("0"))),
        until=until,
        lines=tuple(lines),
    )
