from decimal import Decimal

import pytest
from pydantic import ValidationError

from packages.core.settings import Settings, settings


def test_default_spread_is_a_decimal_fraction() -> None:
    assert isinstance(settings.interest_spread_over_mclr, Decimal)
    assert settings.interest_spread_over_mclr == Decimal("0.02")


def test_malformed_spread_is_rejected_at_construction() -> None:
    with pytest.raises(ValidationError):
        Settings(interest_spread_over_mclr="2%")


def test_percentage_spread_is_rejected_at_construction() -> None:
    with pytest.raises(ValidationError, match="outside plausible range"):
        Settings(interest_spread_over_mclr="2")


def test_valid_spread_is_accepted() -> None:
    assert Settings(interest_spread_over_mclr="0.025").interest_spread_over_mclr == Decimal("0.025")
