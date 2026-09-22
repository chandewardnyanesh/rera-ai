import uuid
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from apps.api.deps import CurrentUser, SessionDep, bearer_token, get_otp_sender
from packages.core.accounts.identifiers import (
    InvalidIdentifier,
    normalize_email,
    normalize_indian_mobile,
)
from packages.core.accounts.otp import (
    OTP_TTL,
    InvalidCode,
    OtpSender,
    TooManyRequests,
    request_otp,
    verify_otp,
)
from packages.core.accounts.sessions import create_session, revoke_session
from packages.core.accounts.users import get_or_create_user
from packages.core.clock import utcnow
from packages.core.settings import settings

router = APIRouter(prefix="/v1/auth", tags=["auth"])


class OtpRequestBody(BaseModel):
    channel: Literal["sms", "email"]
    identifier: str = Field(min_length=3, max_length=254)


class OtpRequestResponse(BaseModel):
    challenge_id: uuid.UUID
    expires_in_seconds: int


class OtpVerifyBody(BaseModel):
    challenge_id: uuid.UUID
    code: str = Field(pattern=r"^[0-9]{6}$")


class SessionResponse(BaseModel):
    token: str
    user_id: uuid.UUID
    expires_in_seconds: int


class MeResponse(BaseModel):
    user_id: uuid.UUID
    phone: str | None
    email: str | None


def _secret() -> bytes:
    return settings.otp_secret.get_secret_value().encode()


@router.post("/otp/request", status_code=202, response_model=OtpRequestResponse)
def request_code(
    body: OtpRequestBody,
    session: SessionDep,
    sender: Annotated[OtpSender, Depends(get_otp_sender)],
) -> OtpRequestResponse:
    try:
        destination = (
            normalize_indian_mobile(body.identifier)
            if body.channel == "sms"
            else normalize_email(body.identifier)
        )
    except InvalidIdentifier as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    try:
        challenge_id = request_otp(
            session,
            channel=body.channel,
            destination=destination,
            secret=_secret(),
            sender=sender,
            now=utcnow(),
        )
    except TooManyRequests as err:
        raise HTTPException(status_code=429, detail=str(err)) from err
    session.commit()
    return OtpRequestResponse(
        challenge_id=challenge_id, expires_in_seconds=int(OTP_TTL.total_seconds())
    )


@router.post("/otp/verify", response_model=SessionResponse)
def verify_code(body: OtpVerifyBody, session: SessionDep) -> SessionResponse:
    now = utcnow()
    try:
        identity = verify_otp(
            session, challenge_id=body.challenge_id, code=body.code, secret=_secret(), now=now
        )
    except InvalidCode as err:
        session.commit()  # keep the failed attempt on record
        raise HTTPException(status_code=400, detail=str(err)) from err
    user = get_or_create_user(session, channel=identity.channel, destination=identity.destination)
    ttl = timedelta(days=settings.session_ttl_days)
    token = create_session(session, user=user, now=now, ttl=ttl)
    session.commit()
    return SessionResponse(
        token=token, user_id=user.id, expires_in_seconds=int(ttl.total_seconds())
    )


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser) -> MeResponse:
    return MeResponse(user_id=user.id, phone=user.phone_e164, email=user.email)


@router.post("/logout", status_code=204)
def logout(session: SessionDep, token: Annotated[str, Depends(bearer_token)]) -> Response:
    revoke_session(session, token=token, now=utcnow())
    session.commit()
    return Response(status_code=204)
