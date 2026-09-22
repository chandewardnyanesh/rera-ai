import os
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api.deps import get_blobstore, get_kek, get_scanner, get_upload_limit
from apps.api.main import app
from apps.api.routes.cases import get_upload_slots
from packages.core.accounts.sessions import create_session
from packages.core.accounts.users import get_or_create_user
from packages.core.clock import utcnow
from packages.core.storage.blobstore import InMemoryBlobStore
from packages.core.storage.crypto import MAGIC
from packages.core.storage.scanner import ScanError
from tests.fakes import INFECTED, StubScanner

client = TestClient(app)
PDF = b"%PDF-1.7\nagreement for sale\n"
LIMIT = 1024


@dataclass
class Storage:
    store: InMemoryBlobStore
    scanner: StubScanner


@pytest.fixture
def storage(api_session: Session) -> Iterator[Storage]:
    storage = Storage(store=InMemoryBlobStore(), scanner=StubScanner())
    kek = os.urandom(32)
    app.dependency_overrides[get_blobstore] = lambda: storage.store
    app.dependency_overrides[get_scanner] = lambda: storage.scanner
    app.dependency_overrides[get_kek] = lambda: kek
    app.dependency_overrides[get_upload_limit] = lambda: LIMIT
    yield storage
    for dependency in (get_blobstore, get_scanner, get_kek, get_upload_limit):
        app.dependency_overrides.pop(dependency, None)


def _headers(session: Session) -> dict[str, str]:
    user = get_or_create_user(
        session, channel="email", destination=f"{uuid.uuid4().hex}@example.com"
    )
    token = create_session(session, user=user, now=utcnow())
    # Mirrors the real sign-in endpoints (apps/api/routes/auth.py), which always
    # commit before returning a token: a shared test session must not let an
    # unrelated 404 elsewhere in the same test roll back this account's creation.
    session.commit()
    return {"Authorization": f"Bearer {token}"}


def _new_case(headers: dict[str, str], title: str = "Flat 1204") -> str:
    response = client.post("/v1/cases", json={"title": title}, headers=headers)
    assert response.status_code == 201
    return str(response.json()["id"])


def _upload(headers: dict[str, str], case_id: str, data: bytes = PDF, name: str = "agreement.pdf"):  # type: ignore[no-untyped-def]
    return client.post(
        f"/v1/cases/{case_id}/documents",
        files={"file": (name, data, "application/pdf")},
        headers=headers,
    )


def test_create_and_list_cases(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    response = client.post(
        "/v1/cases", json={"title": "Flat 1204", "rera_no": "p5170 0000001"}, headers=headers
    )
    assert response.status_code == 201
    assert response.json()["rera_no"] == "P51700000001"
    listed = client.get("/v1/cases", headers=headers).json()
    assert [c["id"] for c in listed] == [response.json()["id"]]


def test_blank_title_is_422(api_session: Session, storage: Storage) -> None:
    response = client.post("/v1/cases", json={"title": "   "}, headers=_headers(api_session))
    assert response.status_code == 422
    assert "title" in response.json()["detail"]


def test_sign_in_is_required(api_session: Session, storage: Storage) -> None:
    assert client.get("/v1/cases").status_code == 401
    assert client.post("/v1/cases", json={"title": "x"}).status_code == 401


def test_upload_and_download_round_trip(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    response = _upload(headers, case_id, name="../Agreement Final.pdf")
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "pdf"
    assert body["original_filename"] == "Agreement Final.pdf"
    assert body["processing_status"] == "pending"
    assert body["duplicate"] is False

    (blob,) = storage.store.blobs.values()
    assert blob.startswith(MAGIC) and PDF not in blob

    downloaded = client.get(f"/v1/cases/{case_id}/documents/{body['id']}/content", headers=headers)
    assert downloaded.status_code == 200
    assert downloaded.content == PDF
    assert downloaded.headers["content-type"] == "application/pdf"
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert downloaded.headers["cache-control"] == "no-store"
    assert "Agreement%20Final.pdf" in downloaded.headers["content-disposition"]


def test_download_filename_carries_the_detected_extension(
    api_session: Session, storage: Storage
) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    body = _upload(headers, case_id, name="payload.exe").json()

    downloaded = client.get(f"/v1/cases/{case_id}/documents/{body['id']}/content", headers=headers)
    assert downloaded.status_code == 200
    assert "payload.exe.pdf" in downloaded.headers["content-disposition"]


def test_duplicate_upload_returns_200_and_is_flagged(
    api_session: Session, storage: Storage
) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    first = _upload(headers, case_id)
    second = _upload(headers, case_id, name="again.pdf")
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["id"] == first.json()["id"]
    assert len(storage.store.blobs) == 1


def test_infected_upload_is_422_and_not_stored(api_session: Session, storage: Storage) -> None:
    storage.scanner.result = INFECTED
    headers = _headers(api_session)
    response = _upload(headers, _new_case(headers))
    assert response.status_code == 422
    assert "virus scan" in response.json()["detail"]
    assert storage.store.blobs == {}


def test_scanner_outage_is_503(api_session: Session, storage: Storage) -> None:
    storage.scanner.error = ScanError("clamd down")
    headers = _headers(api_session)
    assert _upload(headers, _new_case(headers)).status_code == 503
    assert storage.store.blobs == {}


def test_oversized_upload_is_413(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    response = _upload(headers, _new_case(headers), data=b"%PDF-1.7" + b"x" * (LIMIT * 2))
    assert response.status_code == 413


def test_unsupported_upload_is_422(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    response = _upload(headers, _new_case(headers), data=b"MZ\x90\x00", name="agreement.pdf")
    assert response.status_code == 422
    assert "unsupported" in response.json()["detail"]


def test_documents_are_listed(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    uploaded = _upload(headers, case_id).json()
    listed = client.get(f"/v1/cases/{case_id}/documents", headers=headers).json()
    assert [d["id"] for d in listed] == [uploaded["id"]]


def test_other_peoples_cases_look_like_they_do_not_exist(
    api_session: Session, storage: Storage
) -> None:
    owner, stranger = _headers(api_session), _headers(api_session)
    case_id = _new_case(owner)
    document_id = _upload(owner, case_id).json()["id"]

    assert client.get("/v1/cases", headers=stranger).json() == []
    assert client.get(f"/v1/cases/{case_id}/documents", headers=stranger).status_code == 404
    assert _upload(stranger, case_id).status_code == 404
    content_url = f"/v1/cases/{case_id}/documents/{document_id}/content"
    assert client.get(content_url, headers=stranger).status_code == 404


def test_unknown_case_and_document_are_404(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    assert _upload(headers, str(uuid.uuid4())).status_code == 404
    case_id = _new_case(headers)
    missing = f"/v1/cases/{case_id}/documents/{uuid.uuid4()}/content"
    assert client.get(missing, headers=headers).status_code == 404


def test_integrity_failure_on_download_is_a_generic_500(
    api_session: Session, storage: Storage
) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    body = _upload(headers, case_id).json()
    storage.store.blobs.clear()

    downloaded = client.get(f"/v1/cases/{case_id}/documents/{body['id']}/content", headers=headers)
    assert downloaded.status_code == 500
    assert downloaded.json() == {
        "detail": "This document is temporarily unavailable. Please contact support."
    }


def test_commit_failure_removes_the_new_blob(
    api_session: Session, storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)

    def _boom() -> None:
        raise RuntimeError("db exploded")

    monkeypatch.setattr(api_session, "commit", _boom)

    crashing_client = TestClient(app, raise_server_exceptions=False)
    response = crashing_client.post(
        f"/v1/cases/{case_id}/documents",
        files={"file": ("agreement.pdf", PDF, "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 500
    assert storage.store.blobs == {}


class _NeverAvailableSlots:
    def __init__(self) -> None:
        self.calls: list[bool] = []

    def acquire(self, blocking: bool = True) -> bool:
        self.calls.append(blocking)
        return False

    def release(self) -> None:
        raise AssertionError("release should not be called when acquire failed")


def test_too_many_concurrent_uploads_is_503(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    app.dependency_overrides[get_upload_slots] = lambda: _NeverAvailableSlots()
    try:
        response = _upload(headers, case_id)
    finally:
        app.dependency_overrides.pop(get_upload_slots, None)
    assert response.status_code == 503
    assert "Too many uploads" in response.json()["detail"]
    assert storage.store.blobs == {}


def test_no_slot_is_an_immediate_503(api_session: Session, storage: Storage) -> None:
    # A case id that does not exist would be a 404: the 503 proves the slot is
    # taken before the case is looked up, and never waited for.
    slots = _NeverAvailableSlots()
    app.dependency_overrides[get_upload_slots] = lambda: slots
    try:
        response = _upload(_headers(api_session), str(uuid.uuid4()))
    finally:
        app.dependency_overrides.pop(get_upload_slots, None)
    assert response.status_code == 503
    assert slots.calls == [False]


def test_upload_slots_are_released_after_errors(api_session: Session, storage: Storage) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    slots = threading.BoundedSemaphore(1)
    app.dependency_overrides[get_upload_slots] = lambda: slots
    try:
        oversized = _upload(headers, case_id, data=b"%PDF-1.7" + b"x" * (LIMIT * 2))
        unsupported = _upload(headers, case_id, data=b"MZ\x90\x00")
        valid = _upload(headers, case_id)
    finally:
        app.dependency_overrides.pop(get_upload_slots, None)
    assert [oversized.status_code, unsupported.status_code, valid.status_code] == [413, 422, 201]
    assert slots.acquire(blocking=False)


def test_upload_routes_require_sign_in(api_session: Session, storage: Storage) -> None:
    case_id, document_id = uuid.uuid4(), uuid.uuid4()
    assert _upload({}, str(case_id)).status_code == 401
    assert client.get(f"/v1/cases/{case_id}/documents").status_code == 401
    content_url = f"/v1/cases/{case_id}/documents/{document_id}/content"
    assert client.get(content_url).status_code == 401


def test_malformed_uuid_without_a_token_is_401(api_session: Session, storage: Storage) -> None:
    response = _upload({}, "not-a-uuid")
    assert response.status_code == 401
    assert response.json() == {"detail": "Please sign in."}
    assert response.headers["www-authenticate"] == "Bearer"
    assert client.get("/v1/cases/not-a-uuid/documents").status_code == 401


def test_commit_failure_on_a_duplicate_keeps_the_existing_blob(
    api_session: Session, storage: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _headers(api_session)
    case_id = _new_case(headers)
    assert _upload(headers, case_id).status_code == 201
    (original_key,) = storage.store.blobs

    real_commit = api_session.commit
    failures = iter([RuntimeError("db exploded")])

    def _fail_once() -> None:
        error = next(failures, None)
        if error is not None:
            raise error
        real_commit()

    monkeypatch.setattr(api_session, "commit", _fail_once)
    crashing_client = TestClient(app, raise_server_exceptions=False)
    response = crashing_client.post(
        f"/v1/cases/{case_id}/documents",
        files={"file": ("again.pdf", PDF, "application/pdf")},
        headers=headers,
    )
    assert response.status_code == 500
    assert list(storage.store.blobs) == [original_key]
