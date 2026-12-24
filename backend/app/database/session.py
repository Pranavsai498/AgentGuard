"""SQLAlchemy engine and session management."""

from __future__ import annotations

import logging
from collections.abc import Generator
from typing import Any

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings

logger = logging.getLogger(__name__)


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def build_engine(settings: Settings) -> Engine | None:
    """Create a configured SQLAlchemy engine when DATABASE_URL is configured."""
    if not settings.database_configured or settings.database_url is None:
        return None

    url = settings.database_url.get_secret_value().strip()
    is_sqlite = url.startswith("sqlite")

    engine_kwargs: dict[str, Any] = {"future": True}
    if is_sqlite:
        engine_kwargs["pool_pre_ping"] = True
        engine_kwargs["connect_args"] = {"check_same_thread": False}
    else:
        # Proactively recycle remote pooler sockets every 120s instead of paying an extra
        # SELECT 1 round-trip to eu-west-1 on every single API click.
        engine_kwargs["pool_pre_ping"] = False
        engine_kwargs["pool_recycle"] = 120
        engine_kwargs["pool_size"] = max(settings.db_pool_size, 8)
        engine_kwargs["max_overflow"] = max(settings.db_max_overflow, 8)
        engine_kwargs["pool_timeout"] = settings.db_pool_timeout_seconds

    engine = create_engine(url, **engine_kwargs)
    if is_sqlite:
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    return engine


def build_session_factory(engine: Engine | None) -> sessionmaker[Session] | None:
    """Build a session factory bound to the given engine."""
    if engine is None:
        return None
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class DatabaseUnavailableError(RuntimeError):
    """Raised when a route requires a database session but none is configured."""


def get_db(request: Request) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy Session."""
    factory: sessionmaker[Session] | None = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise DatabaseUnavailableError("Database is not configured.")
    session = factory()
    try:
        yield session
    finally:
        session.close()


def check_database_health(engine: Engine | None) -> bool:
    """Execute SELECT 1 safely without leaking connection strings or internals."""
    if engine is None:
        return False
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.warning("Database health probe failed")
        return False
