from sqlalchemy import text

from packages.core.db import Base, session_scope


def test_base_has_metadata() -> None:
    assert Base.metadata is not None


def test_session_scope_executes_query() -> None:
    with session_scope() as session:
        result = session.execute(text("SELECT 1")).scalar_one()
    assert result == 1
