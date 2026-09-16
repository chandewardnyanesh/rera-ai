from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from packages.core.db import SessionFactory
from packages.core.relief.rate_periods import RateChange
from packages.core.relief.rates_store import load_rate_changes


def get_session() -> Iterator[Session]:
    """One session per request. Routes that write must call `session.commit()`."""
    session = SessionFactory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


def get_rate_changes(session: SessionDep) -> list[RateChange]:
    return load_rate_changes(session)
