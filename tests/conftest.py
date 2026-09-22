from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session

from packages.core.db import engine


@pytest.fixture
def db_session() -> Iterator[Session]:
    """A session whose work is always rolled back.

    The session joins an outer transaction; `session.commit()` inside code under
    test only releases a savepoint, so nothing is ever written for real.
    """
    connection = engine.connect()
    outer = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()
