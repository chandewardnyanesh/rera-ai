import base64
from decimal import Decimal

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
    real_key = base64.b64encode(b"k" * 32).decode()
    with pytest.raises(ValidationError, match="console OTP sender"):
        Settings(
            environment="production",
            otp_secret="a-real-secret-value",
            master_key_b64=real_key,
        )


def test_development_defaults_are_the_published_dev_values() -> None:
    s = Settings()
    assert s.otp_secret.get_secret_value() == DEV_OTP_SECRET
    assert s.master_key_b64.get_secret_value() == DEV_MASTER_KEY_B64


def test_secrets_do_not_appear_in_repr() -> None:
    assert DEV_OTP_SECRET not in repr(Settings())
