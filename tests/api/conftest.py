from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest

from apps.api.deps import get_rate_changes
from apps.api.main import app
from packages.core.relief.rate_periods import RateChange

FLAT_RATES = (RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000")),)


@pytest.fixture(autouse=True)
def seeded_rates() -> Iterator[list[RateChange]]:
    """API tests see a known rate history. Mutate the list to vary it."""
    rates = list(FLAT_RATES)
    app.dependency_overrides[get_rate_changes] = lambda: rates
    yield rates
    app.dependency_overrides.pop(get_rate_changes, None)
