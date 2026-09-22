import re

# Python's \d in `re` text mode matches any Unicode decimal digit (e.g. the
# Devanagari digits U+0966-U+096F), not just ASCII 0-9. The database's
# phone_is_indian_e164 CHECK uses POSIX [0-9], which is ASCII-only, so a
# regex built on bare \d could normalise a non-ASCII-digit string into
# something that passes here but violates the CHECK. Restrict to ASCII
# digits explicitly (re.ASCII would also work, but [0-9] keeps the intent
# obvious at each call site).
_INDIAN_MOBILE = re.compile(r"[6-9][0-9]{9}")
_SEPARATORS = re.compile(r"[\s\-().]")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class InvalidIdentifier(ValueError):
    """A phone number or email that cannot identify an account."""


def normalize_indian_mobile(raw: str) -> str:
    """Return an Indian mobile number in E.164 form (+91XXXXXXXXXX)."""
    digits = _SEPARATORS.sub("", raw)
    if digits.startswith("+91"):
        digits = digits[3:]
    elif digits.startswith("0091"):
        digits = digits[4:]
    elif digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    # A trunk zero may follow the country code ("+91 (0) 98200 12345") or stand alone.
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if not _INDIAN_MOBILE.fullmatch(digits):
        raise InvalidIdentifier("enter a 10-digit Indian mobile number")
    return "+91" + digits


def normalize_email(raw: str) -> str:
    """Return a trimmed, lowercased email address."""
    # A trailing dot is a fully-qualified domain; the mailbox is the same without it.
    value = raw.strip().lower().rstrip(".")
    if len(value) > 254 or not _EMAIL.fullmatch(value):
        raise InvalidIdentifier("enter a valid email address")
    return value
