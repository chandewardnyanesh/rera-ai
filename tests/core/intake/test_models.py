import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.intake.models import Case, Document, DocumentAccess

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _user(session: Session) -> User:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@example.com")
    session.add(user)
    session.flush()
    return user


def _case(session: Session, user: User) -> Case:
    case = Case(
        id=uuid.uuid4(),
        user_id=user.id,
        title="Delayed flat",
        wrapped_dek=b"\x00" * 64,
        kek_id="v1",
    )
    session.add(case)
    session.flush()
    return case


def _document(case: Case, user: User, sha: str = "a" * 64, **overrides: object) -> Document:
    fields: dict[str, object] = {
        "id": uuid.uuid4(),
        "case_id": case.id,
        "uploaded_by": user.id,
        "original_filename": "agreement.pdf",
        "kind": "pdf",
        "media_type": "application/pdf",
        "size_bytes": 1024,
        "sha256": sha,
        "storage_key": f"cases/{case.id}/documents/{uuid.uuid4()}",
        "scanner": "clamd",
        "scanned_at": NOW,
    }
    fields.update(overrides)
    return Document(**fields)


def test_document_is_stored_pending_processing(db_session: Session) -> None:
    user = _user(db_session)
    case = _case(db_session, user)
    document = _document(case, user)
    db_session.add(document)
    db_session.flush()
    db_session.refresh(document)
    assert document.processing_status == "pending"
    assert document.uploaded_at is not None


def test_same_file_twice_in_one_case_is_rejected(db_session: Session) -> None:
    user = _user(db_session)
    case = _case(db_session, user)
    db_session.add_all([_document(case, user), _document(case, user)])
    with pytest.raises(IntegrityError, match="uq_documents_case_id"):
        db_session.flush()


def test_same_file_in_different_cases_is_allowed(db_session: Session) -> None:
    user = _user(db_session)
    db_session.add_all(
        [_document(_case(db_session, user), user), _document(_case(db_session, user), user)]
    )
    db_session.flush()


def test_unknown_kind_is_rejected(db_session: Session) -> None:
    user = _user(db_session)
    db_session.add(_document(_case(db_session, user), user, kind="spreadsheet"))
    with pytest.raises(IntegrityError, match="known_kind"):
        db_session.flush()


def test_empty_document_is_rejected(db_session: Session) -> None:
    user = _user(db_session)
    db_session.add(_document(_case(db_session, user), user, size_bytes=0))
    with pytest.raises(IntegrityError, match="non_empty"):
        db_session.flush()


def test_deleting_a_case_deletes_its_documents_and_access_log(db_session: Session) -> None:
    user = _user(db_session)
    case = _case(db_session, user)
    document = _document(case, user)
    db_session.add(document)
    db_session.flush()
    db_session.add(DocumentAccess(document_id=document.id, user_id=user.id, action="upload"))
    db_session.flush()

    # Capture ids first: the ORM objects are expired and their rows deleted below.
    case_id, document_id = case.id, document.id
    db_session.execute(delete(Case).where(Case.id == case_id))
    db_session.expire_all()
    assert db_session.scalar(select(Document).where(Document.id == document_id)) is None
    assert (
        db_session.scalar(select(DocumentAccess).where(DocumentAccess.document_id == document_id))
        is None
    )


def test_access_action_is_constrained(db_session: Session) -> None:
    user = _user(db_session)
    case = _case(db_session, user)
    document = _document(case, user)
    db_session.add(document)
    db_session.flush()
    db_session.add(DocumentAccess(document_id=document.id, user_id=user.id, action="share"))
    with pytest.raises(IntegrityError, match="known_action"):
        db_session.flush()
