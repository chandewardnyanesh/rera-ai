import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.intake.models import Case, Document, DocumentAccess
from packages.core.intake.sniff import UnsupportedFile, detect, sanitize_filename
from packages.core.storage.blobstore import BlobNotFound, BlobStore
from packages.core.storage.crypto import (
    DecryptionError,
    decrypt_document,
    encrypt_document,
    unwrap_data_key,
)
from packages.core.storage.scanner import ScanError, Scanner, ScanTooLarge

logger = logging.getLogger("rera.intake")


class UploadRejected(ValueError):
    """The file was refused. The message is safe to show the user."""


class FileTooLarge(UploadRejected):
    pass


class ScannerUnavailable(RuntimeError):
    """Scanning could not run, so nothing was stored."""


@dataclass(frozen=True)
class UploadOutcome:
    document: Document
    created: bool


def storage_key(case_id: uuid.UUID, document_id: uuid.UUID) -> str:
    return f"cases/{case_id}/documents/{document_id}"


def _find_by_hash(session: Session, case: Case, digest: str) -> Document | None:
    return session.scalar(
        select(Document).where(Document.case_id == case.id, Document.sha256 == digest)
    )


def _format_mb(max_bytes: int) -> str:
    mb = max_bytes / (1024 * 1024)
    return f"{mb:.1f}" if mb < 10 else f"{mb:.0f}"


def _delete_quietly(blobstore: BlobStore, key: str) -> None:
    """Best-effort cleanup. Never masks the error that triggered it."""
    try:
        blobstore.delete(key)
    except Exception:
        logger.warning("failed to delete orphaned blob %s", key, exc_info=True)


def accept_upload(
    session: Session,
    *,
    case: Case,
    user: User,
    filename: str,
    data: bytes,
    blobstore: BlobStore,
    scanner: Scanner,
    kek: bytes,
    max_bytes: int,
    now: datetime,
) -> UploadOutcome:
    """Validate, scan, encrypt, and store one file. Flushes; the caller commits.

    Order matters: nothing reaches storage until the type is recognised and the
    scan is clean. A byte-identical file already in the case is returned as is.
    """
    if case.user_id != user.id:
        raise PermissionError("this case does not belong to the user")
    if not data:
        raise UploadRejected("the file is empty")
    if len(data) > max_bytes:
        raise FileTooLarge(f"the file is larger than {_format_mb(max_bytes)} MB")
    try:
        detected = detect(data, filename)
    except UnsupportedFile as err:
        raise UploadRejected(str(err)) from err

    digest = hashlib.sha256(data).hexdigest()
    existing = _find_by_hash(session, case, digest)
    if existing is not None:
        return UploadOutcome(document=existing, created=False)

    try:
        result = scanner.scan(data)
    except ScanTooLarge as err:
        logger.warning("upload too large to scan for case %s: %s", case.id, err)
        raise FileTooLarge("this file is too large to scan") from err
    except ScanError as err:
        logger.error("virus scan unavailable for case %s: %s", case.id, err)
        raise ScannerUnavailable(
            "virus scanning is temporarily unavailable; please try again shortly"
        ) from err
    if not result.clean:
        logger.warning("infected upload refused for case %s: %s", case.id, result.signature)
        raise UploadRejected("this file failed the virus scan and was not stored")

    document_id = uuid.uuid4()
    key = storage_key(case.id, document_id)
    dek = unwrap_data_key(case.wrapped_dek, kek=kek, case_id=case.id)
    blobstore.put(key, encrypt_document(data, dek=dek, case_id=case.id, document_id=document_id))

    document = Document(
        id=document_id,
        case_id=case.id,
        uploaded_by=user.id,
        original_filename=sanitize_filename(filename),
        kind=detected.kind,
        media_type=detected.media_type,
        size_bytes=len(data),
        sha256=digest,
        storage_key=key,
        scanner=result.scanner,
        scanned_at=now,
    )
    try:
        with session.begin_nested():
            session.add(document)
            session.flush()
            session.add(
                DocumentAccess(document_id=document_id, user_id=user.id, action="upload", at=now)
            )
    except IntegrityError:
        # The same file was stored by a concurrent request between our check and insert.
        _delete_quietly(blobstore, key)
        raced = _find_by_hash(session, case, digest)
        if raced is None:
            raise
        return UploadOutcome(document=raced, created=False)
    except BaseException:
        # Anything else between storing the blob and recording its document
        # (a DB error, a cancellation) must not leave the blob stranded.
        _delete_quietly(blobstore, key)
        raise
    return UploadOutcome(document=document, created=True)


def read_document(
    session: Session,
    *,
    document: Document,
    case: Case,
    user: User,
    blobstore: BlobStore,
    kek: bytes,
    now: datetime,
) -> bytes:
    """Decrypt a stored document, verify it against its recorded hash, log access."""
    if document.case_id != case.id or case.user_id != user.id:
        raise PermissionError("this document does not belong to the user")
    dek = unwrap_data_key(case.wrapped_dek, kek=kek, case_id=case.id)
    try:
        blob = blobstore.get(document.storage_key)
    except BlobNotFound:
        logger.critical(
            "document integrity failure: case=%s document=%s reason=%s",
            case.id,
            document.id,
            "blob not found",
        )
        raise
    try:
        data = decrypt_document(blob, dek=dek, case_id=case.id, document_id=document.id)
    except DecryptionError:
        logger.critical(
            "document integrity failure: case=%s document=%s reason=%s",
            case.id,
            document.id,
            "decryption failed",
        )
        raise
    if hashlib.sha256(data).hexdigest() != document.sha256:
        logger.critical(
            "document integrity failure: case=%s document=%s reason=%s",
            case.id,
            document.id,
            "hash mismatch",
        )
        raise DecryptionError("stored document does not match its recorded hash")
    session.add(DocumentAccess(document_id=document.id, user_id=user.id, action="download", at=now))
    session.flush()
    return data


def get_case_document(session: Session, *, case: Case, document_id: uuid.UUID) -> Document | None:
    return session.scalar(
        select(Document).where(Document.id == document_id, Document.case_id == case.id)
    )


def list_documents(session: Session, *, case: Case) -> list[Document]:
    return list(
        session.scalars(
            select(Document)
            .where(Document.case_id == case.id)
            .order_by(Document.uploaded_at, Document.id)
        )
    )
