import base64
import binascii
from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from packages.core.relief.rate_periods import validate_spread

# Published development values. The production guard refuses to start with them.
DEV_OTP_SECRET = "dev-only-otp-secret-do-not-use-in-production"
DEV_MASTER_KEY_B64 = base64.b64encode(b"\x00" * 32).decode()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://rera:rera@localhost:5432/rera"
    redis_url: str = "redis://localhost:6379/0"
    environment: Literal["development", "test", "production"] = "development"

    # Prescribed interest = SBI highest MCLR + this spread, as a fraction (0.02 = 2%).
    # Config, NOT a constant — verify against current Maharashtra rules.
    # Parsed from its string form, so no float ever touches it, and validated here
    # so a bad value stops the process at startup instead of failing every request.
    interest_spread_over_mclr: Decimal = Decimal("0.02")

    # Accounts. Only the console sender exists until DLT registration completes;
    # production refuses to start with it.
    otp_secret: SecretStr = SecretStr(DEV_OTP_SECRET)
    otp_sender: Literal["console"] = "console"
    session_ttl_days: int = Field(default=30, ge=1, le=90)

    # Document storage. The master key (KEK) wraps a data key per case.
    master_key_b64: SecretStr = SecretStr(DEV_MASTER_KEY_B64)
    master_key_id: str = Field(default="v1", min_length=1, max_length=16)
    s3_endpoint_url: str | None = "http://localhost:8333"
    s3_bucket: str = "rera-documents"
    s3_access_key_id: SecretStr = SecretStr("rera-dev")
    s3_secret_access_key: SecretStr = SecretStr("rera-dev-secret")
    s3_region: str = "us-east-1"

    # Virus scanning and upload limits.
    clamd_host: str = "localhost"
    clamd_port: int = 3310
    max_upload_bytes: int = Field(default=25 * 1024 * 1024, gt=0)
    # Each upload holds ~75-100 MB at peak (raw bytes, scan buffer, ciphertext).
    # Bounds how many can run at once in a single process.
    max_concurrent_uploads: int = Field(default=8, ge=1)

    @field_validator("interest_spread_over_mclr")
    @classmethod
    def _spread_is_plausible(cls, value: Decimal) -> Decimal:
        validate_spread(value)
        return value

    @field_validator("master_key_b64")
    @classmethod
    def _master_key_is_32_bytes(cls, value: SecretStr) -> SecretStr:
        try:
            raw = base64.b64decode(value.get_secret_value(), validate=True)
        except (binascii.Error, ValueError) as err:
            raise ValueError("master_key_b64 must be base64") from err
        if len(raw) != 32:
            raise ValueError("master_key_b64 must decode to exactly 32 bytes")
        return value

    @model_validator(mode="after")
    def _production_guard(self) -> "Settings":
        # Runs first, in every environment (not just production): the
        # development/constant master key must never be paired with a real
        # object store, whether that happens in a dev deployment pointed at
        # a real bucket by mistake or in production. The production-only
        # checks below are unchanged in order and message.
        key = self.master_key()
        is_dev_or_constant_key = key == base64.b64decode(DEV_MASTER_KEY_B64) or len(set(key)) == 1
        if is_dev_or_constant_key:
            endpoint_host = urlsplit(self.s3_endpoint_url or "").hostname
            if endpoint_host not in ("localhost", "127.0.0.1", "s3"):
                raise ValueError(
                    "the development master key may only be used with a local object store"
                )

        if self.environment != "production":
            return self
        if self.otp_secret.get_secret_value() == DEV_OTP_SECRET:
            raise ValueError("production must not use the development OTP secret")
        if len(self.otp_secret.get_secret_value()) < 32:
            raise ValueError("production OTP secret must be at least 32 characters")
        if is_dev_or_constant_key:
            raise ValueError("production must not use the development master key")
        endpoint_host = urlsplit(self.s3_endpoint_url or "").hostname
        if self.s3_endpoint_url is None or endpoint_host in ("localhost", "127.0.0.1"):
            raise ValueError("production must set S3_ENDPOINT_URL to the real object store")
        if self.otp_sender == "console":
            raise ValueError("production must not use the console OTP sender")
        return self

    def master_key(self) -> bytes:
        return base64.b64decode(self.master_key_b64.get_secret_value())


def load_settings() -> Settings:
    """Build settings, reporting problems without echoing any submitted value."""
    try:
        return Settings()
    except ValidationError as err:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'settings'}: {e['msg']}"
            for e in err.errors(include_input=False, include_url=False)
        )
        raise RuntimeError(f"invalid configuration: {problems}") from None


settings = load_settings()
