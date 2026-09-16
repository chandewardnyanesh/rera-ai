from datetime import UTC, datetime


def utcnow() -> datetime:
    """The single source of "now" for timestamps the application writes."""
    return datetime.now(UTC)
