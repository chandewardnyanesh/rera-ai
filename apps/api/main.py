from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from packages.core.relief.interest import MAX_TRANCHE_AMOUNT
from packages.core.relief.rate_periods import RateChange
from packages.core.settings import settings
from packages.core.triage import TriageInput, run_triage

IST = ZoneInfo("Asia/Kolkata")


def today_ist() -> date:
    return datetime.now(tz=IST).date()


app = FastAPI(title="RERA AI API")

# Seeded MCLR history. Plan 2 replaces this with the mclr_rates table.
_RATES = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000"))]

# The earliest date we have any SBI MCLR rate for. Requests referencing a
# first payment before this date cannot be assessed without inventing a
# rate, so the route rejects them explicitly (see `triage` below). This
# whole check disappears once Plan 2 loads real MCLR history into a
# `mclr_rates` table spanning further back.
EARLIEST_KNOWN_RATE_DATE = _RATES[0].effective_from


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
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/triage", response_model=TriageResponse)
def triage(request: TriageRequest) -> TriageResponse:
    if request.first_payment_on < EARLIEST_KNOWN_RATE_DATE:
        raise HTTPException(
            status_code=422,
            detail=(
                "We do not yet have SBI MCLR history before "
                f"{EARLIEST_KNOWN_RATE_DATE.isoformat()}, so we cannot estimate interest "
                f"for a payment made on {request.first_payment_on.isoformat()}. Your case "
                "may still be valid — please contact us."
            ),
        )

    result = run_triage(
        TriageInput(**request.model_dump()),
        rates=_RATES,
        spread=Decimal(settings.interest_spread_over_mclr),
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
