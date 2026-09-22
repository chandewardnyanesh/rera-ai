from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from packages.core.accounts.models import User
from packages.core.accounts.otp import ConsoleOtpSender, OtpSender
from packages.core.accounts.sessions import resolve_session
from packages.core.clock import utcnow
from packages.core.db import SessionFactory
from packages.core.relief.rate_periods import RateChange
from packages.core.relief.rates_store import load_rate_changes
from packages.core.settings import settings
from packages.core.storage.blobstore import BlobStore, S3BlobStore
from packages.core.storage.scanner import ClamdScanner, Scanner


def get_session() -> Iterator[Session]:
    """One session per request. Routes that write must call `session.commit()`."""
    session = SessionFactory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


def get_rate_changes(session: SessionDep) -> list[RateChange]:
    return load_rate_changes(session)


_bearer = HTTPBearer(auto_error=False)

_UNAUTHENTICATED = HTTPException(
    status_code=401,
    detail="Please sign in.",
    headers={"WWW-Authenticate": "Bearer"},
)


def bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if credentials is None:
        raise _UNAUTHENTICATED
    return credentials.credentials


def current_user(session: SessionDep, token: Annotated[str, Depends(bearer_token)]) -> User:
    user = resolve_session(session, token=token, now=utcnow())
    if user is None:
        raise _UNAUTHENTICATED
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def get_otp_sender() -> OtpSender:
    return ConsoleOtpSender()


@lru_cache(maxsize=1)
def _s3_blobstore() -> S3BlobStore:
    return S3BlobStore.from_settings(settings)


def get_blobstore() -> BlobStore:
    return _s3_blobstore()


def get_scanner() -> Scanner:
    return ClamdScanner.from_settings(settings)


def get_kek() -> bytes:
    return settings.master_key()


def get_upload_limit() -> int:
    return settings.max_upload_bytes


BlobStoreDep = Annotated[BlobStore, Depends(get_blobstore)]
ScannerDep = Annotated[Scanner, Depends(get_scanner)]
KekDep = Annotated[bytes, Depends(get_kek)]
UploadLimitDep = Annotated[int, Depends(get_upload_limit)]
