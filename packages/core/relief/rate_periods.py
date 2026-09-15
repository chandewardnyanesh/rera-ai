from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise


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


def split_into_rate_periods(
    start: date,
    end: date,
    rates: Sequence[RateChange],
    spread: Decimal,
) -> list[RatePeriod]:
    if end < start:
        raise ValueError("end must not precede start")
    if start == end:
        return []
    if not rates:
        raise ValueError("no MCLR rate known for the requested span")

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
        applicable = max(
            (r for r in ordered if r.effective_from <= period_start),
            key=lambda r: r.effective_from,
        )
        periods.append(RatePeriod(period_start, period_end, applicable.mclr + spread))
    return periods
