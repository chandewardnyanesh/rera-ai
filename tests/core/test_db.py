import pytest
from sqlalchemy import text

from packages.core.db import Base, session_scope


def test_base_has_metadata() -> None:
    assert Base.metadata is not None


def test_session_scope_executes_query() -> None:
    with session_scope() as session:
        result = session.execute(text("SELECT 1")).scalar_one()
    assert result == 1


def test_session_scope_rolls_back_on_exception() -> None:
    class Boom(Exception):
        pass

    with session_scope() as session:
        session.execute(text("CREATE TABLE IF NOT EXISTS _rollback_probe (id int)"))
        session.execute(text("DELETE FROM _rollback_probe"))
    try:
        with pytest.raises(Boom), session_scope() as session:
            session.execute(text("INSERT INTO _rollback_probe (id) VALUES (1)"))
            raise Boom()

        with session_scope() as session:
            count = session.execute(text("SELECT count(*) FROM _rollback_probe")).scalar_one()
        assert count == 0
    finally:
        with session_scope() as session:
            session.execute(text("DROP TABLE IF EXISTS _rollback_probe"))
