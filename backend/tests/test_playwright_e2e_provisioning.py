import pytest

from tests.provision_playwright_e2e import (
    ProvisioningError,
    _admin_url,
    _run_id_name,
)


RUN_ID = "a" * 32


def test_e2e_database_requires_explicit_disposable_opt_in(monkeypatch):
    monkeypatch.delenv("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE", raising=False)
    monkeypatch.setenv(
        "CAMPUS_E2E_ADMIN_DATABASE_URL",
        "postgresql+asyncpg://postgres@127.0.0.1/postgres",
    )

    with pytest.raises(ProvisioningError, match="DISPOSABLE_DATABASE_OPT_IN_REQUIRED"):
        _admin_url()


def test_e2e_database_refuses_non_loopback_admin_host(monkeypatch):
    monkeypatch.setenv("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE", "1")
    monkeypatch.setenv(
        "CAMPUS_E2E_ADMIN_DATABASE_URL",
        "postgresql+asyncpg://postgres@db.example.test/postgres",
    )

    with pytest.raises(ProvisioningError, match="ADMIN_DATABASE_MUST_BE_LOOPBACK_POSTGRES"):
        _admin_url()


def test_e2e_database_requires_postgres_maintenance_database(monkeypatch):
    monkeypatch.setenv("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE", "1")
    monkeypatch.setenv(
        "CAMPUS_E2E_ADMIN_DATABASE_URL",
        "postgresql+asyncpg://postgres@127.0.0.1/campusloop_prod",
    )

    with pytest.raises(ProvisioningError, match="ADMIN_DATABASE_MUST_BE_LOOPBACK_POSTGRES"):
        _admin_url()


def test_e2e_database_name_is_bound_to_generated_run_id():
    assert _run_id_name(RUN_ID) == f"campusloop_e2e_{RUN_ID}"
    with pytest.raises(ProvisioningError, match="INVALID_RUN_ID"):
        _run_id_name("not-a-run-id")
