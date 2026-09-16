from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

from packages.core.relief.delay import compute_delay
from packages.core.relief.interest import Tranche, compute_interest
from packages.core.relief.rate_periods import RateChange

# Resolved relative to this file (not the working directory) so the suite
# collects the same fixtures regardless of where pytest is invoked from.
CASE_DIR = Path(__file__).parent.parent / "fixtures" / "cases"
CASE_FILES = sorted(CASE_DIR.glob("*.yaml"))


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _rates(inputs: dict[str, Any]) -> list[RateChange]:
    return [
        RateChange(effective_from=r["effective_from"], mclr=Decimal(r["mclr"]))
        for r in inputs["rates"]
    ]


def _tranches(inputs: dict[str, Any]) -> list[Tranche]:
    return [Tranche(paid_on=t["paid_on"], amount=Decimal(t["amount"])) for t in inputs["tranches"]]


def test_at_least_one_golden_case_exists() -> None:
    assert CASE_FILES, "golden case suite must not be empty"


def test_fixture_dates_parse_as_dates() -> None:
    case = _load(CASE_FILES[0])
    assert isinstance(case["inputs"]["promised_date"], date)


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.stem)
def test_golden_case(path: Path) -> None:
    case = _load(path)
    inputs, expected = case["inputs"], case["expected"]

    delay = compute_delay(
        promised_date=inputs["promised_date"],
        grace_period_months=inputs["grace_period_months"],
        possession_given_on=inputs["possession_given_on"],
        as_of=inputs["as_of"],
    )
    assert delay.status.value == expected["delay_status"]
    assert delay.has_claim is expected["has_claim"]
    assert delay.effective_due_date == expected["effective_due_date"]
    assert delay.delay_days == expected["delay_days"]
    assert delay.measured_to == expected["measured_to"]

    common = {
        "tranches": _tranches(inputs),
        "until": delay.measured_to,
        "rates": _rates(inputs),
        "spread": Decimal(inputs["spread"]),
    }

    if not delay.has_claim:
        assert expected["withdrawal_interest"] is None
        assert expected["delay_interest"] is None
        return

    withdrawal = compute_interest(**common)
    delay_interest = compute_interest(**common, accrue_from=delay.effective_due_date)

    assert withdrawal.total_principal == Decimal(expected["total_principal"])
    assert withdrawal.total_interest == Decimal(expected["withdrawal_interest"])
    assert delay_interest.total_interest == Decimal(expected["delay_interest"])

    # The annexed working must add up to the figure that is pleaded.
    assert sum(line.interest for line in withdrawal.lines) == withdrawal.total_interest
    assert sum(line.interest for line in delay_interest.lines) == delay_interest.total_interest


@pytest.mark.parametrize("path", CASE_FILES, ids=lambda p: p.stem)
def test_delay_interest_never_exceeds_withdrawal_interest(path: Path) -> None:
    """Delay interest starts no earlier than withdrawal interest, so it is never larger."""
    case = _load(path)
    expected = case["expected"]
    if not expected["has_claim"]:
        pytest.skip("no claim")
    assert Decimal(expected["delay_interest"]) <= Decimal(expected["withdrawal_interest"])
