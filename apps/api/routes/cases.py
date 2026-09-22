import threading
import uuid
from datetime import datetime
from typing import Annotated, Protocol
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from apps.api.deps import (
    BlobStoreDep,
    CurrentUser,
    KekDep,
    ScannerDep,
    SessionDep,
    UploadLimitDep,
)
from packages.core.accounts.models import User
from packages.core.clock import utcnow
from packages.core.intake.cases import InvalidCase, create_case, get_owned_case, list_cases
from packages.core.intake.models import Case
from packages.core.intake.sniff import download_filename
from packages.core.intake.upload import (
    FileTooLarge,
    ScannerUnavailable,
    UploadRejected,
    accept_upload,
    delete_quietly,
    get_case_document,
    list_documents,
    read_document,
)
from packages.core.settings import settings
from packages.core.storage.blobstore import BlobNotFound
from packages.core.storage.crypto import DecryptionError

router = APIRouter(prefix="/v1/cases", tags=["cases"])

# Bounds how many uploads run at once in this process: each holds ~75-100 MB at
# peak (raw bytes, scan buffer, ciphertext), so unbounded concurrency risks OOM.
_upload_slots = threading.BoundedSemaphore(settings.max_concurrent_uploads)

_TOO_MANY_UPLOADS = "Too many uploads in progress; please try again shortly."
_DOCUMENT_UNAVAILABLE = "This document is temporarily unavailable. Please contact support."


class UploadSlots(Protocol):
    def acquire(self, blocking: bool = ...) -> bool: ...

    def release(self) -> None: ...


def get_upload_slots() -> UploadSlots:
    return _upload_slots


UploadSlotsDep = Annotated[UploadSlots, Depends(get_upload_slots)]


class CaseCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    rera_no: str | None = Field(default=None, max_length=40)


class CaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    rera_no: str | None
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    kind: str
    media_type: str
    size_bytes: int
    sha256: str
    processing_status: str
    uploaded_at: datetime
    duplicate: bool = False


def _owned_case(session: Session, case_id: uuid.UUID, user: User) -> Case:
    case = get_owned_case(session, case_id=case_id, user=user)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    return case


@router.post("", status_code=201, response_model=CaseOut)
def create(body: CaseCreate, session: SessionDep, user: CurrentUser, kek: KekDep) -> CaseOut:
    try:
        case = create_case(
            session,
            user=user,
            title=body.title,
            rera_no=body.rera_no,
            kek=kek,
            kek_id=settings.master_key_id,
        )
    except InvalidCase as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    session.commit()
    session.refresh(case)
    return CaseOut.model_validate(case)


@router.get("", response_model=list[CaseOut])
def index(session: SessionDep, user: CurrentUser) -> list[CaseOut]:
    return [CaseOut.model_validate(case) for case in list_cases(session, user=user)]


@router.post(
    "/{case_id}/documents",
    status_code=201,
    response_model=DocumentOut,
    responses={200: {"description": "This exact file is already in the case."}},
)
def upload(
    case_id: uuid.UUID,
    file: UploadFile,
    response: Response,
    session: SessionDep,
    user: CurrentUser,
    blobstore: BlobStoreDep,
    scanner: ScannerDep,
    kek: KekDep,
    limit: UploadLimitDep,
    slots: UploadSlotsDep,
) -> DocumentOut:
    # Taken first and never waited for: a queued upload would otherwise hold a
    # worker thread and a database connection while it waits.
    if not slots.acquire(blocking=False):
        raise HTTPException(status_code=503, detail=_TOO_MANY_UPLOADS)
    try:
        case = _owned_case(session, case_id, user)
        data = file.file.read(limit + 1)
        try:
            outcome = accept_upload(
                session,
                case=case,
                user=user,
                filename=file.filename or "upload",
                data=data,
                blobstore=blobstore,
                scanner=scanner,
                kek=kek,
                max_bytes=limit,
                now=utcnow(),
            )
        except FileTooLarge as err:
            raise HTTPException(status_code=413, detail=str(err)) from err
        except UploadRejected as err:
            raise HTTPException(status_code=422, detail=str(err)) from err
        except ScannerUnavailable as err:
            raise HTTPException(status_code=503, detail=str(err)) from err
        try:
            session.commit()
        except Exception:
            if outcome.created:
                delete_quietly(blobstore, outcome.document.storage_key)
            raise
    finally:
        slots.release()
    session.refresh(outcome.document)
    if not outcome.created:
        response.status_code = 200
    return DocumentOut.model_validate(outcome.document).model_copy(
        update={"duplicate": not outcome.created}
    )


@router.get("/{case_id}/documents", response_model=list[DocumentOut])
def documents(case_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> list[DocumentOut]:
    case = _owned_case(session, case_id, user)
    return [DocumentOut.model_validate(d) for d in list_documents(session, case=case)]


@router.get("/{case_id}/documents/{document_id}/content")
def content(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    blobstore: BlobStoreDep,
    kek: KekDep,
) -> Response:
    case = _owned_case(session, case_id, user)
    document = get_case_document(session, case=case, document_id=document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    try:
        data = read_document(
            session,
            document=document,
            case=case,
            user=user,
            blobstore=blobstore,
            kek=kek,
            now=utcnow(),
        )
    except (BlobNotFound, DecryptionError) as err:
        raise HTTPException(status_code=500, detail=_DOCUMENT_UNAVAILABLE) from err
    session.commit()
    filename = download_filename(document.original_filename, document.media_type)
    return Response(
        content=data,
        media_type=document.media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
