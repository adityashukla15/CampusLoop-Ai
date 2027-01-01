"""Provide test playwright e2e provisioning functionality and tests."""

import pytest

from tests.provision_playwright_e2e import (
    ProvisioningError,
    _admin_url,
    _run_id_name,
)
from tests.seed_campus_e2e_admin import _validated_database_url


RUN_ID = "a" * 32
SEED_DATABASE_URL = (
    f"postgresql+asyncpg://postgres@127.0.0.1:5432/campusloop_e2e_{RUN_ID}"
)


def _set_valid_seed_database_environment(monkeypatch):
    """Perform the set valid seed database environment operation."""
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE", "1")
    monkeypatch.setenv("CAMPUS_E2E_DATABASE_URL", SEED_DATABASE_URL)
    monkeypatch.setenv("CAMPUS_E2E_RUN_ID", RUN_ID)
    monkeypatch.setenv("DATABASE_URL", SEED_DATABASE_URL)


def test_e2e_database_requires_explicit_disposable_opt_in(monkeypatch):
    """Verify e2e database requires explicit disposable opt in."""
    monkeypatch.delenv("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE", raising=False)
    monkeypatch.setenv(
        "CAMPUS_E2E_ADMIN_DATABASE_URL",
        "postgresql+asyncpg://postgres@127.0.0.1/postgres",
    )

    with pytest.raises(ProvisioningError, match="DISPOSABLE_DATABASE_OPT_IN_REQUIRED"):
        _admin_url()


def test_e2e_database_refuses_non_loopback_admin_host(monkeypatch):
    """Verify e2e database refuses non loopback admin host."""
    monkeypatch.setenv("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE", "1")
    monkeypatch.setenv(
        "CAMPUS_E2E_ADMIN_DATABASE_URL",
        "postgresql+asyncpg://postgres@db.example.test/postgres",
    )

    with pytest.raises(
        ProvisioningError, match="ADMIN_DATABASE_MUST_BE_LOOPBACK_POSTGRES"
    ):
        _admin_url()


def test_e2e_database_requires_postgres_maintenance_database(monkeypatch):
    """Verify e2e database requires postgres maintenance database."""
    monkeypatch.setenv("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE", "1")
    monkeypatch.setenv(
        "CAMPUS_E2E_ADMIN_DATABASE_URL",
        "postgresql+asyncpg://postgres@127.0.0.1/campusloop_prod",
    )

    with pytest.raises(
        ProvisioningError, match="ADMIN_DATABASE_MUST_BE_LOOPBACK_POSTGRES"
    ):
        _admin_url()


def test_e2e_database_name_is_bound_to_generated_run_id():
    """Verify e2e database name is bound to generated run id."""
    assert _run_id_name(RUN_ID) == f"campusloop_e2e_{RUN_ID}"
    with pytest.raises(ProvisioningError, match="INVALID_RUN_ID"):
        _run_id_name("not-a-run-id")


def test_seed_requires_explicit_disposable_database_opt_in(monkeypatch):
    """Verify seed requires explicit disposable database opt in."""
    _set_valid_seed_database_environment(monkeypatch)
    monkeypatch.delenv("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE")

    with pytest.raises(RuntimeError, match="explicit disposable-database opt-in"):
        _validated_database_url()


def test_seed_requires_testing_environment(monkeypatch):
    """Verify seed requires testing environment."""
    _set_valid_seed_database_environment(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")

    with pytest.raises(RuntimeError, match="APP_ENV=testing"):
        _validated_database_url()


@pytest.mark.parametrize(
    "database_url",
    [
        f"postgresql+asyncpg://postgres@db.example.test:5432/campusloop_e2e_{RUN_ID}",
        "postgresql+asyncpg://postgres@127.0.0.1:5432/campusloop_test",
    ],
)
def test_seed_rejects_non_run_scoped_database_targets(monkeypatch, database_url):
    """Verify seed rejects non run scoped database targets."""
    _set_valid_seed_database_environment(monkeypatch)
    monkeypatch.setenv("CAMPUS_E2E_DATABASE_URL", database_url)
    monkeypatch.setenv("DATABASE_URL", database_url)

    with pytest.raises(RuntimeError, match="Refusing to seed a database"):
        _validated_database_url()


def test_seed_accepts_matching_disposable_run_database(monkeypatch):
    """Verify seed accepts matching disposable run database."""
    _set_valid_seed_database_environment(monkeypatch)

    assert _validated_database_url() == SEED_DATABASE_URL


def test_seed_requires_database_url_to_match_provisioned_database(monkeypatch):
    """Verify seed requires database url to match provisioned database."""
    _set_valid_seed_database_environment(monkeypatch)
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres@127.0.0.1:5432/campusloop_test",
    )

    with pytest.raises(RuntimeError, match="Refusing to seed a database"):
        _validated_database_url()
