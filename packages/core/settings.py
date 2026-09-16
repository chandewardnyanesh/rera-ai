from decimal import Decimal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from packages.core.relief.rate_periods import validate_spread


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://rera:rera@localhost:5432/rera"
    redis_url: str = "redis://localhost:6379/0"
    environment: str = "development"

    # Prescribed interest = SBI highest MCLR + this spread, as a fraction (0.02 = 2%).
    # Config, NOT a constant — verify against current Maharashtra rules.
    # Parsed from its string form, so no float ever touches it, and validated here
    # so a bad value stops the process at startup instead of failing every request.
    interest_spread_over_mclr: Decimal = Decimal("0.02")

    @field_validator("interest_spread_over_mclr")
    @classmethod
    def _spread_is_plausible(cls, value: Decimal) -> Decimal:
        validate_spread(value)
        return value


settings = Settings()
