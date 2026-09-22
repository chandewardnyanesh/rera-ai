import logging
import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.accounts.users import get_or_create_user
from packages.core.intake import upload as upload_module
from packages.core.intake.cases import create_case
from packages.core.intake.models import Case, Document, DocumentAccess
from packages.core.intake.upload import (
    FileTooLarge,
    ScannerUnavailable,
    UploadRejected,
    accept_upload,
    get_case_document,
    list_documents,
    read_document,
)
from packages.core.storage.blobstore import BlobNotFound, InMemoryBlobStore
from packages.core.storage.crypto import (
    MAGIC,
    DecryptionError,
    encrypt_document,
    unwrap_data_key,
)
from packages.core.storage.scanner import ScanError, ScanTooLarge
from tests.fakes import INFECTED, StubScanner

KEK = os.urandom(32)
NOW = datetime(2026, 1, 1, tzinfo=UTC)
PDF = b"%PDF-1.7\nagreement for sale, possession by 31 December 2020\n"
LIMIT = 1024 * 1024


def _setup(session: Session) -> tuple[User, Case]:
    user = get_or_create_user(
        session, channel="email", destination=f"{uuid.uuid4().hex}@example.com"
    )
    case = create_case(session, user=user, title="Flat", rera_no=None, kek=KEK, kek_id="v1")
    return user, case


def _upload(
    session: Session,
    user: User,
    case: Case,
    store: InMemoryBlobStore,
    scanner: StubScanner,
    data: bytes = PDF,
    filename: str = "../Agreement.pdf",
    max_bytes: int = LIMIT,
):  # type: ignore[no-untyped-def]
    return accept_upload(
        session,
        case=case,
        user=user,
        filename=filename,
        data=data,
        blobstore=store,
        scanner=scanner,
        kek=KEK,
        max_bytes=max_bytes,
        now=NOW,
    )


def _documents(session: Session, case: Case) -> list[Document]:
    return list(session.scalars(select(Document).where(Document.case_id == case.id)))


def test_upload_stores_only_ciphertext_and_records_the_document(db_session: Session) -> None:
    user, case = _setup(db_session)
    store, scanner = InMemoryBlobStore(), StubScanner()
    outcome = _upload(db_session, user, case, store, scanner)

    assert outcome.created is True
    document = outcome.document
    assert document.kind == "pdf"
    assert document.media_type == "application/pdf"
    assert document.size_bytes == len(PDF)
    assert document.original_filename == "Agreement.pdf"
    assert document.scanner == "stub"
    assert document.storage_key == f"cases/{case.id}/documents/{document.id}"

    blob = store.blobs[document.storage_key]
    assert blob.startswith(MAGIC)
    assert PDF not in blob
    actions = db_session.scalars(
        select(DocumentAccess.action).where(DocumentAccess.document_id == document.id)
    ).all()
    assert actions == ["upload"]


def test_read_returns_the_original_bytes_and_logs_the_download(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    document = _upload(db_session, user, case, store, StubScanner()).document
    data = read_document(
        db_session, document=document, case=case, user=user, blobstore=store, kek=KEK, now=NOW
    )
    assert data == PDF
    actions = db_session.scalars(
        select(DocumentAccess.action)
        .where(DocumentAccess.document_id == document.id)
        .order_by(DocumentAccess.id)
    ).all()
    assert actions == ["upload", "download"]


def test_duplicate_upload_is_not_stored_or_scanned_twice(db_session: Session) -> None:
    user, case = _setup(db_session)
    store, scanner = InMemoryBlobStore(), StubScanner()
    first = _upload(db_session, user, case, store, scanner)
    second = _upload(db_session, user, case, store, scanner, filename="copy.pdf")
    assert second.created is False
    assert second.document.id == first.document.id
    assert scanner.calls == 1
    assert len(store.blobs) == 1


def test_infected_file_is_refused_and_nothing_is_stored(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    with pytest.raises(UploadRejected, match="virus scan"):
        _upload(db_session, user, case, store, StubScanner(result=INFECTED))
    assert store.blobs == {}
    assert _documents(db_session, case) == []


def test_scanner_outage_refuses_the_upload(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    with pytest.raises(ScannerUnavailable):
        _upload(db_session, user, case, store, StubScanner(error=ScanError("down")))
    assert store.blobs == {}
    assert _documents(db_session, case) == []


def test_file_too_large_for_the_scanner_is_refused_as_too_large(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    with pytest.raises(FileTooLarge):
        _upload(
            db_session,
            user,
            case,
            store,
            StubScanner(error=ScanTooLarge("INSTREAM size limit exceeded. ERROR")),
        )
    assert store.blobs == {}
    assert _documents(db_session, case) == []


def test_empty_file_is_refused(db_session: Session) -> None:
    user, case = _setup(db_session)
    with pytest.raises(UploadRejected, match="empty"):
        _upload(db_session, user, case, InMemoryBlobStore(), StubScanner(), data=b"")


def test_oversized_file_is_refused(db_session: Session) -> None:
    user, case = _setup(db_session)
    with pytest.raises(FileTooLarge):
        _upload(db_session, user, case, InMemoryBlobStore(), StubScanner(), max_bytes=10)


def test_unsupported_file_is_refused_before_scanning(db_session: Session) -> None:
    user, case = _setup(db_session)
    scanner = StubScanner()
    with pytest.raises(UploadRejected, match="unsupported"):
        _upload(
            db_session, user, case, InMemoryBlobStore(), scanner, data=b"MZ\x90", filename="a.pdf"
        )
    assert scanner.calls == 0


def test_blob_moved_onto_another_document_fails_to_decrypt(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    first = _upload(db_session, user, case, store, StubScanner()).document
    second = _upload(db_session, user, case, store, StubScanner(), data=PDF + b"second").document
    store.blobs[second.storage_key] = store.blobs[first.storage_key]
    with pytest.raises(DecryptionError):
        read_document(
            db_session, document=second, case=case, user=user, blobstore=store, kek=KEK, now=NOW
        )


def test_replaced_content_fails_the_integrity_check(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    document = _upload(db_session, user, case, store, StubScanner()).document
    dek = unwrap_data_key(case.wrapped_dek, kek=KEK, case_id=case.id)
    store.blobs[document.storage_key] = encrypt_document(
        b"%PDF-1.7 forged", dek=dek, case_id=case.id, document_id=document.id
    )
    with pytest.raises(DecryptionError, match="recorded hash"):
        read_document(
            db_session, document=document, case=case, user=user, blobstore=store, kek=KEK, now=NOW
        )


def test_another_users_case_is_refused(db_session: Session) -> None:
    _, case = _setup(db_session)
    stranger, _ = _setup(db_session)
    with pytest.raises(PermissionError):
        _upload(db_session, stranger, case, InMemoryBlobStore(), StubScanner())


def test_documents_are_listed_and_fetched_within_their_case(db_session: Session) -> None:
    user, case = _setup(db_session)
    _, other_case = _setup(db_session)
    document = _upload(db_session, user, case, InMemoryBlobStore(), StubScanner()).document
    assert [d.id for d in list_documents(db_session, case=case)] == [document.id]
    assert get_case_document(db_session, case=case, document_id=document.id) is not None
    assert get_case_document(db_session, case=other_case, document_id=document.id) is None


class _RaisingDeleteBlobStore:
    """Wraps a real blob store but always fails to delete."""

    def __init__(self, inner: InMemoryBlobStore) -> None:
        self._inner = inner

    def put(self, key: str, data: bytes) -> None:
        self._inner.put(key, data)

    def get(self, key: str) -> bytes:
        return self._inner.get(key)

    def delete(self, key: str) -> None:
        raise RuntimeError("blob store is unreachable")


def test_concurrent_duplicate_upload_returns_the_winner_and_leaves_one_blob(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, case = _setup(db_session)
    store, scanner = InMemoryBlobStore(), StubScanner()
    first = _upload(db_session, user, case, store, scanner)

    # Simulate two requests racing on the same bytes: the pre-scan dedupe lookup
    # for the second request misses (the winner hasn't committed yet), so it
    # proceeds to scan, encrypt, and attempt the insert, which then collides.
    original_find = upload_module._find_by_hash
    calls = {"n": 0}

    def flaky_find(session: Session, case: Case, digest: str) -> Document | None:
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return original_find(session, case, digest)

    monkeypatch.setattr(upload_module, "_find_by_hash", flaky_find)

    second = _upload(db_session, user, case, store, scanner, filename="copy.pdf")

    assert second.created is False
    assert second.document.id == first.document.id
    assert len(store.blobs) == 1
    assert len(_documents(db_session, case)) == 1
    # The session must still be usable after the caught IntegrityError.
    assert [d.id for d in list_documents(db_session, case=case)] == [first.document.id]


def test_blob_is_removed_when_the_insert_fails(db_session: Session) -> None:
    user, case = _setup(db_session)
    store, scanner = InMemoryBlobStore(), StubScanner()
    with pytest.raises(DataError):
        accept_upload(
            db_session,
            case=case,
            user=user,
            filename="a.pdf",
            data=PDF,
            blobstore=store,
            scanner=scanner,
            kek=KEK,
            max_bytes=LIMIT,
            now="not-a-date",  # type: ignore[arg-type]
        )
    assert store.blobs == {}


def test_failed_blob_cleanup_does_not_mask_the_original_error(db_session: Session) -> None:
    user, case = _setup(db_session)
    store = _RaisingDeleteBlobStore(InMemoryBlobStore())
    scanner = StubScanner()
    with pytest.raises(DataError):
        accept_upload(
            db_session,
            case=case,
            user=user,
            filename="a.pdf",
            data=PDF,
            blobstore=store,
            scanner=scanner,
            kek=KEK,
            max_bytes=LIMIT,
            now="not-a-date",  # type: ignore[arg-type]
        )


def test_stranger_cannot_read_a_document_and_no_download_is_recorded(db_session: Session) -> None:
    user, case = _setup(db_session)
    stranger, _ = _setup(db_session)
    store = InMemoryBlobStore()
    document = _upload(db_session, user, case, store, StubScanner()).document
    with pytest.raises(PermissionError):
        read_document(
            db_session,
            document=document,
            case=case,
            user=stranger,
            blobstore=store,
            kek=KEK,
            now=NOW,
        )
    actions = db_session.scalars(
        select(DocumentAccess.action).where(DocumentAccess.document_id == document.id)
    ).all()
    assert actions == ["upload"]


def test_integrity_failure_is_logged_critically_and_not_audited(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    document = _upload(db_session, user, case, store, StubScanner()).document
    dek = unwrap_data_key(case.wrapped_dek, kek=KEK, case_id=case.id)
    store.blobs[document.storage_key] = encrypt_document(
        b"%PDF-1.7 forged", dek=dek, case_id=case.id, document_id=document.id
    )
    caplog.set_level(logging.CRITICAL, logger="rera.intake")
    with pytest.raises(DecryptionError):
        read_document(
            db_session, document=document, case=case, user=user, blobstore=store, kek=KEK, now=NOW
        )
    critical_records = [r for r in caplog.records if r.levelno == logging.CRITICAL]
    assert len(critical_records) == 1
    assert critical_records[0].name == "rera.intake"
    assert str(document.id) in critical_records[0].getMessage()
    actions = db_session.scalars(
        select(DocumentAccess.action).where(DocumentAccess.document_id == document.id)
    ).all()
    assert actions == ["upload"]


def test_missing_blob_is_logged_critically(
    db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    user, case = _setup(db_session)
    store = InMemoryBlobStore()
    document = _upload(db_session, user, case, store, StubScanner()).document
    del store.blobs[document.storage_key]
    caplog.set_level(logging.CRITICAL, logger="rera.intake")
    with pytest.raises(BlobNotFound):
        read_document(
            db_session, document=document, case=case, user=user, blobstore=store, kek=KEK, now=NOW
        )
    critical_records = [r for r in caplog.records if r.levelno == logging.CRITICAL]
    assert len(critical_records) == 1
    assert str(document.id) in critical_records[0].getMessage()


def test_size_limit_message_is_readable(db_session: Session) -> None:
    user, case = _setup(db_session)
    max_bytes = 512 * 1024
    with pytest.raises(FileTooLarge, match="0.5 MB"):
        _upload(
            db_session,
            user,
            case,
            InMemoryBlobStore(),
            StubScanner(),
            data=b"x" * (max_bytes + 1),
            max_bytes=max_bytes,
        )
