from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from packages.core.relief.delay import compute_delay
from packages.core.relief.interest import Tranche, compute_interest
from packages.core.relief.rate_periods import RateChange

DISCLAIMER = (
    "This is not legal advice. RERA AI is a self-help document preparation and "
    "information tool. These figures are indicative, based only on what you "
    "entered, and are not a prediction of what any authority will award."
)

ESTIMATE_BASIS = (
    "This estimate treats the whole amount you have paid as if it were paid on "
    "your first payment date. A full analysis computes interest receipt by "
    "receipt, which usually gives a lower figure."
)

WITHDRAW_DESCRIPTION = (
    "Withdraw from the project: a refund of what you have paid, with interest "
    "from the date of each payment (section 18(1))."
)

STAY_DESCRIPTION = (
    "Continue in the project: interest for every month of delay, from the date "
    "possession fell due until you get possession (proviso to section 18(1))."
)

DOCUMENT_CHECKLIST = (
    "Registered agreement for sale",
    "All payment receipts and bank statements",
    "Allotment letter",
    "Builder correspondence (email and WhatsApp)",
    "Brochure and advertisements relied on",
    "Possession letter or occupancy certificate, if received",
)


@dataclass(frozen=True)
class TriageInput:
    rera_no: str
    promised_date: date
    grace_period_months: int
    possession_given_on: date | None
    total_paid: Decimal
    first_payment_on: date
    as_of: date


@dataclass(frozen=True)
class RemedyEstimate:
    """One of the two elections open to an allottee under section 18."""

    remedy: str  # "withdraw" | "stay"
    description: str
    interest: Decimal
    amount_claimable: Decimal


@dataclass(frozen=True)
class TriageResult:
    is_delayed: bool
    delay_days: int
    effective_due_date: date
    total_paid: Decimal
    remedies: tuple[RemedyEstimate, ...] = ()
    candidate_modules: tuple[str, ...] = ()
    document_checklist: tuple[str, ...] = DOCUMENT_CHECKLIST
    estimate_basis: str = ESTIMATE_BASIS
    disclaimer: str = DISCLAIMER


def run_triage(
    data: TriageInput,
    *,
    rates: Sequence[RateChange],
    spread: Decimal,
) -> TriageResult:
    """Free-tier assessment from a handful of user-entered facts.

    Runs no document processing and calls no language model. When possession is
    late it returns BOTH section 18 remedies, because the choice between them is
    the allottee's and they yield different amounts.
    """
    delay = compute_delay(
        promised_date=data.promised_date,
        grace_period_months=data.grace_period_months,
        possession_given_on=data.possession_given_on,
        as_of=data.as_of,
    )

    if not delay.has_claim:
        return TriageResult(
            is_delayed=False,
            delay_days=0,
            effective_due_date=delay.effective_due_date,
            total_paid=data.total_paid,
        )

    tranches = [Tranche(paid_on=data.first_payment_on, amount=data.total_paid)]
    withdrawal = compute_interest(
        tranches=tranches, until=delay.measured_to, rates=rates, spread=spread
    )
    staying = compute_interest(
        tranches=tranches,
        until=delay.measured_to,
        rates=rates,
        spread=spread,
        accrue_from=delay.effective_due_date,
    )

    return TriageResult(
        is_delayed=True,
        delay_days=delay.delay_days,
        effective_due_date=delay.effective_due_date,
        total_paid=data.total_paid,
        remedies=(
            RemedyEstimate(
                remedy="withdraw",
                description=WITHDRAW_DESCRIPTION,
                interest=withdrawal.total_interest,
                amount_claimable=data.total_paid + withdrawal.total_interest,
            ),
            RemedyEstimate(
                remedy="stay",
                description=STAY_DESCRIPTION,
                interest=staying.total_interest,
                amount_claimable=staying.total_interest,
            ),
        ),
        candidate_modules=("mh.s18.possession_delay",),
    )
