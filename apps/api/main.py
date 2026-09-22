import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from apps.api.deps import get_rate_changes
from apps.api.routes.auth import router as auth_router
from apps.api.routes.cases import router as cases_router
from apps.api.upload_limits import UploadBodyLimit
from packages.core.relief.interest import MAX_TRANCHE_AMOUNT
from packages.core.relief.rate_periods import RateChange
from packages.core.settings import settings
from packages.core.triage import TriageInput, run_triage

IST = ZoneInfo("Asia/Kolkata")

logger = logging.getLogger("rera.api")

GENERIC_UNPROCESSABLE = (
    "We could not process these details. Please check the dates and amounts you entered."
)


def today_ist() -> date:
    return datetime.now(tz=IST).date()


# Multipart framing (boundaries, part headers) on top of the largest file allowed.
MULTIPART_OVERHEAD_BYTES = 64 * 1024

app = FastAPI(title="RERA AI API")
app.add_middleware(
    UploadBodyLimit, max_body_bytes=settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES
)
app.include_router(auth_router)
app.include_router(cases_router)


class TriageRequest(BaseModel):
    rera_no: str
    promised_date: date
    grace_period_months: int = Field(ge=0, le=120)
    possession_given_on: date | None
    total_paid: Decimal = Field(gt=0, le=MAX_TRANCHE_AMOUNT, decimal_places=2)
    first_payment_on: date
    as_of: date

    @model_validator(mode="after")
    def _check_dates(self) -> "TriageRequest":
        if self.as_of > today_ist():
            raise ValueError("as_of must not be in the future")
        if self.first_payment_on > self.as_of:
            raise ValueError("first_payment_on must not be after as_of")
        if self.possession_given_on is not None and self.possession_given_on > self.as_of:
            raise ValueError("possession_given_on must not be after as_of")
        return self


class RemedyResponse(BaseModel):
    remedy: str
    description: str
    interest: Decimal
    amount_claimable: Decimal


class TriageResponse(BaseModel):
    is_delayed: bool
    delay_days: int
    effective_due_date: date
    total_paid: Decimal
    remedies: list[RemedyResponse]
    candidate_modules: list[str]
    document_checklist: list[str]
    estimate_basis: str
    disclaimer: str


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
    # Log the route template, not the concrete path, so identifiers such as
    # case ids in the URL never reach the logs.
    route = getattr(request.scope.get("route"), "path", "<unmatched route>")
    logger.warning("rejected by domain validation: %s %s: %s", request.method, route, exc)
    return JSONResponse(status_code=422, content={"detail": GENERIC_UNPROCESSABLE})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/triage", response_model=TriageResponse)
def triage(
    request: TriageRequest,
    rates: Annotated[list[RateChange], Depends(get_rate_changes)],
) -> TriageResponse:
    if not rates:
        raise HTTPException(
            status_code=503,
            detail="Interest rate history has not been loaded yet. Please try again later.",
        )
    earliest = min(rate.effective_from for rate in rates)
    if request.first_payment_on < earliest:
        raise HTTPException(
            status_code=422,
            detail=(
                "We do not yet have SBI MCLR history before "
                f"{earliest.isoformat()}, so we cannot estimate interest "
                f"for a payment made on {request.first_payment_on.isoformat()}. Your case "
                "may still be valid — please contact us."
            ),
        )

    result = run_triage(
        TriageInput(**request.model_dump()),
        rates=rates,
        spread=settings.interest_spread_over_mclr,
    )
    return TriageResponse(
        is_delayed=result.is_delayed,
        delay_days=result.delay_days,
        effective_due_date=result.effective_due_date,
        total_paid=result.total_paid,
        remedies=[
            RemedyResponse(
                remedy=remedy.remedy,
                description=remedy.description,
                interest=remedy.interest,
                amount_claimable=remedy.amount_claimable,
            )
            for remedy in result.remedies
        ],
        candidate_modules=list(result.candidate_modules),
        document_checklist=list(result.document_checklist),
        estimate_basis=result.estimate_basis,
        disclaimer=result.disclaimer,
    )
