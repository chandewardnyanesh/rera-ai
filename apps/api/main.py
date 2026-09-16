from datetime import date
from decimal import Decimal

from fastapi import FastAPI
from pydantic import BaseModel, Field

from packages.core.relief.rate_periods import RateChange
from packages.core.settings import settings
from packages.core.triage import TriageInput, run_triage

app = FastAPI(title="RERA AI API")

# Seeded MCLR history. Plan 2 replaces this with the mclr_rates table.
_RATES = [RateChange(effective_from=date(2020, 1, 1), mclr=Decimal("0.1000"))]


class TriageRequest(BaseModel):
    rera_no: str
    promised_date: date
    grace_period_months: int = Field(ge=0, le=120)
    possession_given_on: date | None
    total_paid: Decimal = Field(gt=0)
    first_payment_on: date
    as_of: date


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


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/triage", response_model=TriageResponse)
def triage(request: TriageRequest) -> TriageResponse:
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
