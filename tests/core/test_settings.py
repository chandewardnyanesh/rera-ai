import base64
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from packages.core.settings import DEV_MASTER_KEY_B64, DEV_OTP_SECRET, Settings, settings


def test_default_spread_is_a_decimal_fraction() -> None:
    assert isinstance(settings.interest_spread_over_mclr, Decimal)
    assert settings.interest_spread_over_mclr == Decimal("0.02")


def test_malformed_spread_is_rejected_at_construction() -> None:
    with pytest.raises(ValidationError):
        Settings(interest_spread_over_mclr="2%")


def test_percentage_spread_is_rejected_at_construction() -> None:
    with pytest.raises(ValidationError, match="outside plausible range"):
        Settings(interest_spread_over_mclr="2")


def test_valid_spread_is_accepted() -> None:
    assert Settings(interest_spread_over_mclr="0.025").interest_spread_over_mclr == Decimal("0.025")


def test_master_key_decodes_to_32_bytes() -> None:
    assert len(Settings().master_key()) == 32


def test_master_key_of_wrong_length_is_rejected() -> None:
    short = base64.b64encode(b"x" * 16).decode()
    with pytest.raises(ValidationError, match="32 bytes"):
        Settings(master_key_b64=short)


def test_master_key_that_is_not_base64_is_rejected() -> None:
    with pytest.raises(ValidationError, match="base64"):
        Settings(master_key_b64="not base64 !!")


def test_production_refuses_development_secrets() -> None:
    with pytest.raises(ValidationError, match="development OTP secret"):
        Settings(environment="production")


def test_production_refuses_the_console_otp_sender() -> None:
    # Needs to clear the OTP-length, master-key, and storage-endpoint checks first
    # to actually exercise the console-sender guard — not a weakening of the test.
    real_key = base64.b64encode(bytes(range(32))).decode()
    with pytest.raises(ValidationError, match="console OTP sender"):
        Settings(
            environment="production",
            otp_secret="a-real-secret-value-that-is-at-least-32-chars",
            master_key_b64=real_key,
            s3_endpoint_url="https://account.r2.cloudflarestorage.com",
        )


def test_development_defaults_are_the_published_dev_values() -> None:
    s = Settings()
    assert s.otp_secret.get_secret_value() == DEV_OTP_SECRET
    assert s.master_key_b64.get_secret_value() == DEV_MASTER_KEY_B64


def test_secrets_do_not_appear_in_repr() -> None:
    assert DEV_OTP_SECRET not in repr(Settings())


def test_production_refuses_an_alternate_encoding_of_the_dev_key() -> None:
    alternate_encoding = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB="
    assert base64.b64decode(alternate_encoding, validate=True) == b"\x00" * 32
    with pytest.raises(ValidationError, match="development master key"):
        Settings(
            environment="production",
            otp_secret="a-real-secret-value-that-is-at-least-32-chars",
            master_key_b64=alternate_encoding,
        )


def test_production_refuses_a_constant_master_key() -> None:
    constant_key = base64.b64encode(b"k" * 32).decode()
    with pytest.raises(ValidationError, match="development master key"):
        Settings(
            environment="production",
            otp_secret="a-real-secret-value-that-is-at-least-32-chars",
            master_key_b64=constant_key,
        )


def test_production_requires_a_long_otp_secret() -> None:
    with pytest.raises(ValidationError, match="at least 32 characters"):
        Settings(
            environment="production",
            otp_secret="short",
            master_key_b64=base64.b64encode(bytes(range(32))).decode(),
            s3_endpoint_url="https://account.r2.cloudflarestorage.com",
        )


def test_production_requires_a_real_storage_endpoint() -> None:
    with pytest.raises(ValidationError, match="S3_ENDPOINT_URL"):
        Settings(
            environment="production",
            otp_secret="a-real-secret-value-that-is-at-least-32-chars",
            master_key_b64=base64.b64encode(bytes(range(32))).decode(),
        )


def test_dev_master_key_is_refused_with_a_remote_object_store() -> None:
    with pytest.raises(ValidationError, match="local object store"):
        Settings(s3_endpoint_url="https://acct.r2.cloudflarestorage.com")


def test_dev_master_key_is_allowed_with_the_compose_object_store() -> None:
    assert Settings(s3_endpoint_url="http://s3:8333").s3_endpoint_url == "http://s3:8333"


def test_configuration_errors_do_not_echo_secrets() -> None:
    env = os.environ.copy()
    env["ENVIRONMENT"] = "production"
    env["OTP_SECRET"] = "leaky-secret-value-that-is-long-enough-123"
    env["MASTER_KEY_B64"] = "not base64 leaky"

    result = subprocess.run(
        [sys.executable, "-c", "import packages.core.settings"],
        cwd=Path(__file__).resolve().parents[2],
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "invalid configuration" in result.stderr
    assert "leaky" not in result.stderr
    assert "leaky" not in result.stdout


def test_master_key_id_must_fit_the_cases_column() -> None:
    with pytest.raises(ValidationError):
        Settings(master_key_id="x" * 17)
