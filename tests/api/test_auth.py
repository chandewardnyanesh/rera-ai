import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.main import app
from packages.core.accounts.models import OtpChallenge
from packages.core.accounts.otp import MAX_ATTEMPTS
from tests.api.conftest import RecordingSender

client = TestClient(app)


def _email() -> str:
    return f"{uuid.uuid4().hex}@Example.com"


def _wrong_code(outbox: RecordingSender) -> str:
    return "000000" if outbox.last_code != "000000" else "111111"


def _sign_in(outbox: RecordingSender, identifier: str, channel: str = "email") -> str:
    requested = client.post(
        "/v1/auth/otp/request", json={"channel": channel, "identifier": identifier}
    )
    assert requested.status_code == 202
    verified = client.post(
        "/v1/auth/otp/verify",
        json={"challenge_id": requested.json()["challenge_id"], "code": outbox.last_code},
    )
    assert verified.status_code == 200
    return str(verified.json()["token"])


def test_email_sign_in_flow(api_session: Session, otp_outbox: RecordingSender) -> None:
    identifier = _email()
    token = _sign_in(otp_outbox, identifier)
    me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == identifier.lower()


def test_phone_sign_in_normalises_the_number(
    api_session: Session, otp_outbox: RecordingSender
) -> None:
    digits = f"9{uuid.uuid4().int % 10**9:09d}"
    token = _sign_in(otp_outbox, f"+91 {digits[:5]} {digits[5:]}", channel="sms")
    me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["phone"] == f"+91{digits}"


def test_signing_in_twice_reaches_the_same_account(
    api_session: Session, otp_outbox: RecordingSender
) -> None:
    identifier = _email()
    first = _sign_in(otp_outbox, identifier)
    second = _sign_in(otp_outbox, identifier)
    ids = {
        client.get("/v1/auth/me", headers={"Authorization": f"Bearer {t}"}).json()["user_id"]
        for t in (first, second)
    }
    assert len(ids) == 1


def test_wrong_code_is_rejected_and_counted(
    api_session: Session, otp_outbox: RecordingSender
) -> None:
    requested = client.post(
        "/v1/auth/otp/request", json={"channel": "email", "identifier": _email()}
    )
    response = client.post(
        "/v1/auth/otp/verify",
        json={"challenge_id": requested.json()["challenge_id"], "code": _wrong_code(otp_outbox)},
    )
    assert response.status_code == 400


def test_failed_attempts_are_recorded_even_though_the_request_fails(
    api_session: Session, otp_outbox: RecordingSender
) -> None:
    requested = client.post(
        "/v1/auth/otp/request", json={"channel": "email", "identifier": _email()}
    )
    assert requested.status_code == 202
    challenge_id = requested.json()["challenge_id"]
    for _ in range(MAX_ATTEMPTS):
        wrong = client.post(
            "/v1/auth/otp/verify",
            json={"challenge_id": challenge_id, "code": _wrong_code(otp_outbox)},
        )
        assert wrong.status_code == 400

    correct = client.post(
        "/v1/auth/otp/verify",
        json={"challenge_id": challenge_id, "code": otp_outbox.last_code},
    )
    assert correct.status_code == 400
    assert "too many attempts" in correct.json()["detail"]

    api_session.expire_all()
    challenge = api_session.get(OtpChallenge, uuid.UUID(challenge_id))
    assert challenge is not None
    assert challenge.attempts == MAX_ATTEMPTS


def test_request_response_is_identical_for_new_and_existing_accounts(
    api_session: Session, otp_outbox: RecordingSender
) -> None:
    existing = _email()
    _sign_in(otp_outbox, existing)

    responses = [
        client.post("/v1/auth/otp/request", json={"channel": "email", "identifier": identifier})
        for identifier in (existing, _email())
    ]
    assert [r.status_code for r in responses] == [202, 202]
    bodies = [r.json() for r in responses]
    assert set(bodies[0]) == set(bodies[1])
    assert bodies[0]["expires_in_seconds"] == bodies[1]["expires_in_seconds"]


def test_invalid_identifier_is_422(api_session: Session, otp_outbox: RecordingSender) -> None:
    response = client.post("/v1/auth/otp/request", json={"channel": "sms", "identifier": "12345"})
    assert response.status_code == 422
    assert "Indian mobile" in response.json()["detail"]
    assert otp_outbox.sent == []


def test_rate_limit_is_429(api_session: Session, otp_outbox: RecordingSender) -> None:
    identifier = _email()
    codes = [
        client.post(
            "/v1/auth/otp/request", json={"channel": "email", "identifier": identifier}
        ).status_code
        for _ in range(4)
    ]
    assert codes == [202, 202, 202, 429]


def test_logout_revokes_the_token(api_session: Session, otp_outbox: RecordingSender) -> None:
    token = _sign_in(otp_outbox, _email())
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post("/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/v1/auth/me", headers=headers).status_code == 401


def test_me_requires_a_token(api_session: Session) -> None:
    for response in (
        client.get("/v1/auth/me"),
        client.get("/v1/auth/me", headers={"Authorization": "Bearer nope"}),
        client.post("/v1/auth/logout"),
    ):
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json() == {"detail": "Please sign in."}


def test_non_ascii_digits_in_the_code_are_rejected(api_session: Session) -> None:
    response = client.post(
        "/v1/auth/otp/verify",
        json={"challenge_id": str(uuid.uuid4()), "code": "\u0967\u0968\u0969\u096a\u096b\u096c"},
    )
    assert response.status_code == 422
