"""Per-tranche interest calculator for s.18 MahaRERA delay-interest claims."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext

from packages.core.relief.rate_periods import (
    RateChange,
    split_into_rate_periods,
    validate_rate_changes,
    validate_spread,
)

DAY_COUNT_BASIS = Decimal("365")
PAISA = Decimal("0.01")
MAX_TRANCHE_AMOUNT = Decimal("10000000000")  # ₹1,000 crore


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
    accrue_from: date | None = None,
) -> InterestComputation:
    """Compute s.18 delay interest, tranche by tranche, with a full working.

    `accrue_from=None` (the default) computes interest for the WITHDRAWAL
    remedy under s.18(1): each tranche accrues from its own `paid_on` date.
    Passing the effective possession due date as `accrue_from` instead
    computes DELAY INTEREST for the stay-in-project remedy under the
    proviso to s.18(1): every tranche accrues from that shared due date
    (or from its own `paid_on` date, if paid later). Which remedy applies,
    and the exact legal basis for each, is subject to counsel's
    confirmation.

    See `compute_delay` (in `packages/core/relief/delay.py`) for how to
    obtain `accrue_from` and `until` from a delay computation.

    Legal-computation assumptions (confirm with counsel before relying on
    this for a filing):

    - Simple (non-compounding) interest — no interest-on-interest.
    - Each tranche accrues from `max(paid_on, accrue_from)` (inclusive; or
      just `paid_on` when `accrue_from` is `None`) to `until` (exclusive);
      a tranche whose accrual start is on or after `until` accrues
      nothing, but its amount still counts toward `total_principal`.
    - Actual/365 fixed day-count: the day count in the numerator is the
      actual number of calendar days in the period, but the denominator is
      always 365 — including in leap years (no 366-day adjustment).
    - Each working line is `principal * annual_rate * days / 365`, rounded
      half-up to the nearest paisa; `total_interest` is the sum of the
      already-rounded lines (not a re-rounding of the unrounded total), so
      the annexed working adds up exactly to the figure pleaded.

    These assumptions must be confirmed by counsel before launch.

    Raises:
        TypeError: if `until` is not exactly a `datetime.date`; if
            `accrue_from` is not `None` and not exactly a `datetime.date`;
            if any `Tranche.paid_on` is not exactly a `datetime.date`; if
            any `Tranche.amount` is not a `Decimal`.
        ValueError: if `tranches` is empty; if `rates` is empty; if any
            tranche amount is not finite, is not positive, exceeds
            `MAX_TRANCHE_AMOUNT`, or is not expressible in whole paise;
            propagated from `validate_spread`/`validate_rate_changes` for
            an invalid spread or rate list; propagated from
            `split_into_rate_periods` for an invalid span.
    """
    if type(until) is not date:
        raise TypeError(f"until must be a datetime.date, got {type(until)!r}")
    if accrue_from is not None and type(accrue_from) is not date:
        raise TypeError(f"accrue_from must be a datetime.date, got {type(accrue_from)!r}")

    if not tranches:
        raise ValueError("at least one tranche is required")

    with localcontext() as ctx:
        ctx.prec = 28

        validate_spread(spread)
        if not rates:
            raise ValueError("at least one MCLR rate is required")
        validate_rate_changes(rates)

        for tranche in tranches:
            if type(tranche.paid_on) is not date:
                raise TypeError(f"paid_on must be a datetime.date, got {type(tranche.paid_on)!r}")
            if not isinstance(tranche.amount, Decimal):
                raise TypeError(f"amount must be a Decimal, got {type(tranche.amount)!r}")
            if not tranche.amount.is_finite():
                raise ValueError("tranche amount must be finite")
            if tranche.amount <= 0:
                raise ValueError("tranche amount must be positive")
            if tranche.amount > MAX_TRANCHE_AMOUNT:
                raise ValueError(f"tranche amount {tranche.amount} exceeds plausible maximum")
            if tranche.amount != tranche.amount.quantize(PAISA):
                raise ValueError("tranche amount must be expressible in whole paise")

        lines: list[InterestLine] = []
        for tranche in tranches:
            start = tranche.paid_on if accrue_from is None else max(tranche.paid_on, accrue_from)
            if start >= until:
                continue
            for period in split_into_rate_periods(start, until, rates, spread):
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

        lines.sort(key=lambda line: (line.paid_on, line.start))

        return InterestComputation(
            total_principal=sum((t.amount for t in tranches), Decimal("0")),
            total_interest=_round(sum((line.interest for line in lines), Decimal("0"))),
            until=until,
            lines=tuple(lines),
        )
