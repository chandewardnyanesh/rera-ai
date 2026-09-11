from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://rera:rera@localhost:5432/rera"
    redis_url: str = "redis://localhost:6379/0"
    environment: str = "development"

    # Prescribed interest = SBI highest MCLR + this spread.
    # Config, NOT a constant — verify against current Maharashtra rules.
    interest_spread_over_mclr: str = "0.02"


settings = Settings()
