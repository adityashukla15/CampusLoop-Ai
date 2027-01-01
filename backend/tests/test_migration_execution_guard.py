"""Provide test migration execution guard functionality and tests."""

import pytest

from scripts.migrate_firestore_to_postgres import (
    validate_execution_target,
    validate_firestore_source,
    validate_reconciliation_target,
)


def test_migration_execution_requires_explicit_confirmation():
    """Verify migration execution requires explicit confirmation."""
    with pytest.raises(RuntimeError, match="FIRESTORE_POSTGRES_MIGRATION_CONFIRMED"):
        validate_execution_target(
            "testing",
            "postgresql+asyncpg://127.0.0.1/campusloop_test",
            None,
        )


def test_migration_execution_rejects_non_test_environment_and_remote_database():
    """Verify migration execution rejects non test environment and remote database."""
    with pytest.raises(RuntimeError, match="APP_ENV=testing"):
        validate_execution_target(
            "production",
            "postgresql+asyncpg://127.0.0.1/campusloop_test",
            "1",
        )

    with pytest.raises(RuntimeError, match="loopback"):
        validate_execution_target(
            "testing",
            "postgresql+asyncpg://db.example.com/campusloop_test",
            "1",
        )

    with pytest.raises(RuntimeError, match="database name containing 'test'"):
        validate_execution_target(
            "testing",
            "postgresql+asyncpg://localhost/campusloop_prod",
            "1",
        )


def test_migration_execution_accepts_confirmed_local_test_database_only():
    """Verify migration execution accepts confirmed local test database only."""
    validate_execution_target(
        "testing",
        "postgresql+asyncpg://localhost/campusloop_test",
        "1",
        True,
        "127.0.0.1:8080",
    )


def test_firestore_source_requires_testing_loopback_emulator():
    """Verify firestore source requires testing loopback emulator."""
    with pytest.raises(RuntimeError, match="Firestore emulator"):
        validate_firestore_source("testing", False, None)

    with pytest.raises(RuntimeError, match="loopback"):
        validate_firestore_source("testing", True, "firestore.example.com:8080")

    validate_firestore_source("testing", True, "127.0.0.1:8080")


def test_read_only_reconciliation_requires_local_test_database():
    """Verify read only reconciliation requires local test database."""
    with pytest.raises(RuntimeError, match="APP_ENV=testing"):
        validate_reconciliation_target(
            "production",
            "postgresql+asyncpg://127.0.0.1/campusloop_test",
        )

    with pytest.raises(RuntimeError, match="loopback"):
        validate_reconciliation_target(
            "testing",
            "postgresql+asyncpg://db.example.com/campusloop_test",
        )
