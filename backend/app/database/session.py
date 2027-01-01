"""Provide session application functionality."""

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings


_async_engines: dict[str, AsyncEngine] = {}


def get_async_engine(database_url: str) -> AsyncEngine:
    """Return async engine."""
    engine = _async_engines.get(database_url)
    if engine is None:
        engine = create_async_engine(
            database_url,
            pool_pre_ping=True,
            pool_recycle=1800,
        )
        _async_engines[database_url] = engine
    return engine


@lru_cache
def get_async_session_factory(database_url: str) -> async_sessionmaker[AsyncSession]:
    """Return async session factory."""
    return async_sessionmaker(
        bind=get_async_engine(database_url),
        class_=AsyncSession,
        expire_on_commit=False,
    )


def get_configured_database_url(settings: Settings | None = None) -> str | None:
    """Return configured database url."""
    return (settings or get_settings()).get_database_url()


async def get_db(settings: Settings | None = None) -> AsyncIterator[AsyncSession]:
    """Return db."""
    database_url = get_configured_database_url(settings)
    if not database_url:
        raise RuntimeError("A PostgreSQL database URL is not configured.")

    session_factory = get_async_session_factory(database_url)
    async with session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        else:
            await session.commit()


async def dispose_database() -> None:
    """Perform the dispose database operation."""
    for engine in tuple(_async_engines.values()):
        await engine.dispose()
    _async_engines.clear()
    get_async_session_factory.cache_clear()


async def check_database_connection(settings: Settings | None = None) -> None:
    """Perform the check database connection operation."""
    database_url = get_configured_database_url(settings)
    if not database_url:
        raise RuntimeError("A PostgreSQL database URL is not configured.")

    from sqlalchemy import text

    engine = get_async_engine(database_url)
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
