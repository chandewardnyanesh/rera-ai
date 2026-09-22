import logging
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.deps import get_rate_changes
from apps.api.main import GENERIC_UNPROCESSABLE, app
from packages.core.relief.models import MclrRate
from packages.core.relief.rate_periods import RateChange

client = TestClient(app)

REQUEST = {
    "rera_no": "P51700000001",
    "promised_date": "2020-12-31",
    "grace_period_months": 6,
    "possession_given_on": None,
    "total_paid": "1000000",
    "first_payment_on": "2021-01-01",
    "as_of": "2022-01-01",
}


def test_triage_endpoint_returns_both_remedies() -> None:
    response = client.post("/v1/triage", json=REQUEST)
    assert response.status_code == 200
    body = response.json()
    assert body["is_delayed"] is True
    assert body["delay_days"] == 185
    assert body["effective_due_date"] == "2021-06-30"

    remedies = {r["remedy"]: r for r in body["remedies"]}
    assert remedies["withdraw"]["interest"] == "120000.00"
    assert remedies["withdraw"]["amount_claimable"] == "1120000.00"
    assert remedies["stay"]["interest"] == "60821.92"

    assert body["disclaimer"].startswith("This is not legal advice")
    assert "first payment" in body["estimate_basis"]


def test_triage_endpoint_rejects_a_bad_request() -> None:
    response = client.post("/v1/triage", json={**REQUEST, "grace_period_months": -1})
    assert response.status_code == 422


def test_possession_after_as_of_is_rejected() -> None:
    response = client.post(
        "/v1/triage",
        json={**REQUEST, "possession_given_on": "2022-06-01", "as_of": "2022-01-01"},
    )
    assert response.status_code == 422


def test_sub_paisa_total_paid_is_rejected() -> None:
    response = client.post("/v1/triage", json={**REQUEST, "total_paid": "1000.005"})
    assert response.status_code == 422


def test_whole_paisa_total_paid_is_accepted() -> None:
    response = client.post("/v1/triage", json={**REQUEST, "total_paid": "1000000.50"})
    assert response.status_code == 200


def test_implausibly_large_total_paid_is_rejected() -> None:
    response = client.post("/v1/triage", json={**REQUEST, "total_paid": "1e30"})
    assert response.status_code == 422


def test_payment_before_known_rate_history_is_rejected() -> None:
    response = client.post(
        "/v1/triage",
        json={**REQUEST, "first_payment_on": "2019-01-01", "as_of": "2022-01-01"},
    )
    assert response.status_code == 422
    assert "MCLR" in response.json()["detail"]


def test_future_as_of_is_rejected() -> None:
    response = client.post("/v1/triage", json={**REQUEST, "as_of": "2099-01-01"})
    assert response.status_code == 422


def test_first_payment_after_as_of_is_rejected() -> None:
    response = client.post(
        "/v1/triage",
        json={**REQUEST, "first_payment_on": "2022-06-01", "as_of": "2022-01-01"},
    )
    assert response.status_code == 422


def test_no_user_input_produces_a_500() -> None:
    bad_payloads = [
        {**REQUEST, "possession_given_on": "2022-06-01", "as_of": "2022-01-01"},
        {**REQUEST, "total_paid": "1000.005"},
        {**REQUEST, "total_paid": "1e30"},
        {**REQUEST, "first_payment_on": "2019-01-01", "as_of": "2022-01-01"},
        {**REQUEST, "as_of": "2099-01-01"},
        {**REQUEST, "first_payment_on": "2022-06-01", "as_of": "2022-01-01"},
        {**REQUEST, "grace_period_months": 121},
        {**REQUEST, "total_paid": "0"},
        {**REQUEST, "promised_date": "not-a-date"},
    ]
    for payload in bad_payloads:
        response = client.post("/v1/triage", json=payload)
        assert response.status_code < 500, (payload, response.status_code, response.text)


def test_missing_rate_history_returns_503(seeded_rates: list[RateChange]) -> None:
    seeded_rates.clear()
    response = client.post("/v1/triage", json=REQUEST)
    assert response.status_code == 503
    assert "rate history" in response.json()["detail"]


def test_earliest_rate_comes_from_the_loaded_history(seeded_rates: list[RateChange]) -> None:
    seeded_rates.insert(0, RateChange(effective_from=date(2018, 1, 1), mclr=Decimal("0.0900")))
    response = client.post("/v1/triage", json={**REQUEST, "first_payment_on": "2019-01-01"})
    assert response.status_code == 200


def test_rate_history_is_read_from_the_database(db_session: Session) -> None:
    db_session.add(
        MclrRate(effective_from=date(1996, 1, 1), annual_rate=Decimal("0.0900"), source="t")
    )
    db_session.flush()
    assert RateChange(date(1996, 1, 1), Decimal("0.0900")) in get_rate_changes(db_session)


def test_domain_errors_are_logged_not_echoed(
    seeded_rates: list[RateChange], caplog: pytest.LogCaptureFixture
) -> None:
    seeded_rates.append(seeded_rates[0])  # duplicate date: the interest engine refuses it
    with caplog.at_level(logging.WARNING, logger="rera.api"):
        response = client.post("/v1/triage", json=REQUEST)
    assert response.status_code == 422
    assert response.json() == {"detail": GENERIC_UNPROCESSABLE}
    assert "duplicate" not in response.text
    assert "duplicate" in caplog.text
    assert "POST /v1/triage" in caplog.text
