import pytest

from packages.core.accounts.identifiers import (
    InvalidIdentifier,
    normalize_email,
    normalize_indian_mobile,
)


@pytest.mark.parametrize(
    "raw",
    [
        "9820012345",
        "98200 12345",
        "+91 98200-12345",
        "+919820012345",
        "919820012345",
        "09820012345",
        "0091 9820012345",
        "(+91) 98200 12345",
        "+91 (0) 98200 12345",
        "+91-0-98200-12345",
    ],
)
def test_indian_mobile_forms_normalise_to_e164(raw: str) -> None:
    assert normalize_indian_mobile(raw) == "+919820012345"


@pytest.mark.parametrize(
    "raw",
    ["5820012345", "982001234", "98200123456", "+1 415 555 0100", "abcdefghij", ""],
)
def test_invalid_mobiles_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidIdentifier, match="10-digit Indian mobile"):
        normalize_indian_mobile(raw)


def test_devanagari_digits_do_not_sneak_past_the_ascii_only_check() -> None:
    # Python's `\d` in `re` matches any Unicode decimal digit, not just ASCII
    # 0-9. A leading ASCII "9" followed by Devanagari digits (e.g. "8 2 0 0 1
    # 2 3 4 5") satisfies a naive `[6-9]\d{9}` pattern, but the database's
    # phone_is_indian_e164 CHECK is `^\+91[6-9][0-9]{9}$` — ASCII-only. If the
    # normaliser let this through, the resulting "+919२२..." string
    # would fail that CHECK at insert time instead of being rejected here
    # with a clear, catchable error.
    with pytest.raises(InvalidIdentifier, match="10-digit Indian mobile"):
        normalize_indian_mobile("9८२००१२३४५")


def test_email_is_trimmed_and_lowercased() -> None:
    assert normalize_email("  Buyer.Name@Example.COM ") == "buyer.name@example.com"


@pytest.mark.parametrize("raw", ["", "no-at-sign", "a@b", "two@@example.com", "a b@example.com"])
def test_invalid_emails_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidIdentifier, match="valid email"):
        normalize_email(raw)


def test_overlong_email_is_rejected() -> None:
    with pytest.raises(InvalidIdentifier):
        normalize_email("a" * 250 + "@example.com")


def test_trailing_dot_in_email_is_dropped() -> None:
    assert normalize_email("Buyer@Example.com.") == "buyer@example.com"
