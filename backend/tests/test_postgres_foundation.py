"""Provide test postgres foundation functionality and tests."""

import asyncio
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.config import Settings
from app.database.session import (
    check_database_connection,
    dispose_database,
    get_async_engine,
    get_async_session_factory,
    get_db,
)


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_development_and_test_database_urls_are_independent():
    """Verify development and test database urls are independent."""
    development = Settings(
        APP_ENV="development",
        DATABASE_URL=None,
        DEVELOPMENT_DATABASE_URL="postgresql://postgres:dev@127.0.0.1:5432/campusloop_dev",
        TEST_DATABASE_URL="postgresql://postgres:test@127.0.0.1:5432/campusloop_test",
        _env_file=None,
    )
    testing = Settings(
        APP_ENV="testing",
        DATABASE_URL=None,
        DEVELOPMENT_DATABASE_URL="postgresql://postgres:dev@127.0.0.1:5432/campusloop_dev",
        TEST_DATABASE_URL="postgresql://postgres:test@127.0.0.1:5432/campusloop_test",
        _env_file=None,
    )

    assert development.get_database_url().endswith("/campusloop_dev")
    assert testing.get_database_url().endswith("/campusloop_test")
    assert "postgresql+asyncpg://" in development.get_database_url()


def test_database_url_must_use_asyncpg_dialect():
    """Verify database url must use asyncpg dialect."""
    with pytest.raises(ValueError, match="asyncpg"):
        Settings(
            APP_ENV="testing",
            DATABASE_URL="postgresql+pyscopg2://postgres@127.0.0.1/campusloop_test",
            _env_file=None,
        )


def test_async_engine_and_session_factory_are_created_for_the_selected_url():
    """Verify async engine and session factory are created for the selected url."""
    database_url = (
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/campusloop_test"
    )

    engine = get_async_engine(database_url)
    factory = get_async_session_factory(database_url)

    assert str(engine.url).startswith("postgresql+asyncpg://")
    assert factory.kw["expire_on_commit"] is False
    asyncio.run(dispose_database())


def test_get_db_commits_on_success():
    """Verify get db commits on success."""
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    session.rollback = AsyncMock()
    session.commit = AsyncMock()

    factory = MagicMock(return_value=session)
    settings = Settings(
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/campusloop_test",
        _env_file=None,
    )

    with patch("app.database.session.get_async_session_factory", return_value=factory):

        async def exercise():
            """Perform the exercise operation."""
            generator = get_db(settings)
            yielded = await generator.__anext__()
            assert yielded is session
            with pytest.raises(StopAsyncIteration):
                await generator.__anext__()

        asyncio.run(exercise())

    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()


def test_get_db_rolls_back_on_error():
    """Verify get db rolls back on error."""
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    session.rollback = AsyncMock()

    factory = MagicMock(return_value=session)
    settings = Settings(
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/campusloop_test",
        _env_file=None,
    )

    with patch("app.database.session.get_async_session_factory", return_value=factory):

        async def exercise():
            """Perform the exercise operation."""
            generator = get_db(settings)
            await generator.__anext__()
            with pytest.raises(RuntimeError):
                await generator.athrow(RuntimeError("test failure"))

        asyncio.run(exercise())

    session.rollback.assert_awaited_once()


def test_database_connection_check_executes_select_one():
    """Verify database connection check executes select one."""
    connection = MagicMock()
    connection.__aenter__ = AsyncMock(return_value=connection)
    connection.__aexit__ = AsyncMock(return_value=False)
    connection.execute = AsyncMock()

    engine = MagicMock()
    engine.connect.return_value = connection

    settings = Settings(
        APP_ENV="testing",
        DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/campusloop_test",
        _env_file=None,
    )

    with patch("app.database.session.get_async_engine", return_value=engine):
        asyncio.run(check_database_connection(settings))

    connection.execute.assert_awaited_once()


@pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_CONNECTION_TESTS") != "1",
    reason="Set RUN_POSTGRES_CONNECTION_TESTS=1 for a disposable PostgreSQL test database.",
)
def test_real_disposable_postgres_connection():
    """Verify real disposable postgres connection."""
    settings = Settings(APP_ENV="testing", _env_file=None)
    asyncio.run(check_database_connection(settings))


def test_alembic_configuration_and_initial_revision_are_valid():
    """Verify alembic configuration and initial revision are valid."""
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_current_head() == "20261231_0010"
    revision = scripts.get_revision("20261225_0001")
    assert revision.down_revision is None
