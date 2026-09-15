from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from packages.core.db import Base


class MclrRate(Base):
    """SBI highest MCLR, in force from `effective_from` until the next row.

    `annual_rate` is a fraction: 0.1000 means 10% per annum. The plausibility
    band `[0.01, 0.30]` is deliberately generous, but it catches both a
    percentage entered as a whole number (10.00) and a misplaced decimal
    point (0.885 for 8.85%).

    `recorded_at` timestamps when a row was entered. A correction to a rate
    currently overwrites the row in place; correction history is planned
    alongside the rate-ingestion job in Plan 2.
    """

    __tablename__ = "mclr_rates"
    __table_args__ = (
        CheckConstraint(
            "annual_rate >= 0.01 AND annual_rate <= 0.30", name="rate_is_plausible_fraction"
        ),
    )

    effective_from: Mapped[date] = mapped_column(Date, primary_key=True)
    annual_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    source: Mapped[str] = mapped_column(String(256))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
