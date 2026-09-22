from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import MetaData, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from packages.core.settings import settings

# Sized so every upload slot can hold a connection with room left for the rest of
# the API; a request that still cannot get one fails after 10 s instead of 30 s.
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=settings.max_concurrent_uploads + 5,
    max_overflow=10,
    pool_timeout=10,
)
SessionFactory = sessionmaker(bind=engine, expire_on_commit=False)

NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


@contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionFactory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
