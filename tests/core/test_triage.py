from datetime import date
from decimal import Decimal

from packages.core.relief.rate_periods import RateChange
from packages.core.triage import TriageInput, run_triage

FLAT = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000"))]
OLDER = [RateChange(effective_from=date(2019, 1, 1), mclr=Decimal("0.0900"))]
SPREAD = Decimal("0.02")

DELAYED = TriageInput(
    rera_no="P51700000001",
    promised_date=date(2020, 12, 31),
    grace_period_months=6,
    possession_given_on=None,
    total_paid=Decimal("1000000"),
    first_payment_on=date(2021, 1, 1),
    as_of=date(2022, 1, 1),
)


def _by_remedy(result: object, remedy: str) -> object:
    return next(r for r in result.remedies if r.remedy == remedy)  # type: ignore[attr-defined]


def test_triage_reports_the_delay() -> None:
    result = run_triage(DELAYED, rates=FLAT, spread=SPREAD)
    assert result.is_delayed is True
    assert result.delay_days == 185
    assert result.effective_due_date == date(2021, 6, 30)
    assert result.candidate_modules == ("mh.s18.possession_delay",)


def test_triage_offers_both_section_18_remedies() -> None:
    result = run_triage(DELAYED, rates=FLAT, spread=SPREAD)
    assert [r.remedy for r in result.remedies] == ["withdraw", "stay"]

    withdraw = _by_remedy(result, "withdraw")
    assert withdraw.interest == Decimal("120000.00")
    assert withdraw.amount_claimable == Decimal("1120000.00")

    stay = _by_remedy(result, "stay")
    assert stay.interest == Decimal("60821.92")
    assert stay.amount_claimable == Decimal("60821.92")


def test_stay_interest_never_exceeds_withdrawal_interest() -> None:
    result = run_triage(DELAYED, rates=FLAT, spread=SPREAD)
    assert _by_remedy(result, "stay").interest <= _by_remedy(result, "withdraw").interest


def test_delivered_late_measures_to_the_handover_date() -> None:
    result = run_triage(
        TriageInput(
            rera_no="P51700000002",
            promised_date=date(2019, 12, 31),
            grace_period_months=0,
            possession_given_on=date(2020, 12, 31),
            total_paid=Decimal("2000000"),
            first_payment_on=date(2019, 1, 1),
            as_of=date(2021, 6, 1),
        ),
        rates=OLDER,
        spread=SPREAD,
    )
    assert result.delay_days == 366
    assert _by_remedy(result, "withdraw").interest == Decimal("440000.00")
    assert _by_remedy(result, "stay").interest == Decimal("220602.74")


def test_triage_reports_no_claim_when_not_yet_due() -> None:
    result = run_triage(
        TriageInput(
            rera_no="P51700000003",
            promised_date=date(2030, 1, 1),
            grace_period_months=0,
            possession_given_on=None,
            total_paid=Decimal("1000000"),
            first_payment_on=date(2021, 1, 1),
            as_of=date(2022, 1, 1),
        ),
        rates=FLAT,
        spread=SPREAD,
    )
    assert result.is_delayed is False
    assert result.delay_days == 0
    assert result.remedies == ()
    assert result.candidate_modules == ()


def test_triage_always_returns_checklist_disclaimer_and_basis() -> None:
    result = run_triage(DELAYED, rates=FLAT, spread=SPREAD)
    assert "Registered agreement for sale" in result.document_checklist
    assert result.disclaimer.startswith("This is not legal advice")
    assert "first payment" in result.estimate_basis
