from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from packages.core.db import Base


class MclrRate(Base):
    """SBI highest MCLR, in force from `effective_from` until the next row.

    `annual_rate` is a fraction: 0.1000 means 10% per annum.
    """

    __tablename__ = "mclr_rates"
    __table_args__ = (
        CheckConstraint("annual_rate > 0 AND annual_rate < 1", name="rate_is_fraction"),
    )

    effective_from: Mapped[date] = mapped_column(Date, primary_key=True)
    annual_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    source: Mapped[str] = mapped_column(String(256))
