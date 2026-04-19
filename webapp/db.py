"""Database engine + session plumbing.

SQLAlchemy 2.x style. Session is a request-scoped dependency in FastAPI routes. Postgres in
production (FedRAMP-compliant tenants ship with Aurora PG or Azure Flex Server); SQLite for
local dev so new users don't need to install anything.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from webapp.config import get_settings

_settings = get_settings()

_connect_args: dict[str, Any] = {}
if _settings.database_url.startswith("sqlite"):
    _connect_args = {"check_same_thread": False}

engine = create_engine(
    _settings.database_url,
    pool_pre_ping=True,
    future=True,
    connect_args=_connect_args,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    """Shared declarative base for every ORM model."""


@event.listens_for(engine, "connect")
def _fk_pragma(dbapi_conn, _):  # noqa: ANN001
    # Enforce foreign keys on SQLite so referential integrity matches Postgres.
    if _settings.database_url.startswith("sqlite"):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency - yields a request-scoped session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables. In production use Alembic; this is for first-run and tests."""
    from webapp import models  # noqa: F401 - import registers mappers
    Base.metadata.create_all(bind=engine)
