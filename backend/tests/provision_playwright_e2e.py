"""Provide provision playwright e2e functionality and tests."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine


BACKEND_ROOT = Path(__file__).resolve().parents[1]
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
DATABASE_MARKER_PREFIX = "campusloop-playwright-e2e:"


class ProvisioningError(RuntimeError):
    """Represent ProvisioningError data and behavior."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _run_id_name(run_id: str) -> str:
    """Perform the run id name operation."""
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ProvisioningError("INVALID_RUN_ID")
    return f"campusloop_e2e_{run_id}"


def _admin_url() -> URL:
    """Perform the admin url operation."""
    if os.environ.get("CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE") != "1":
        raise ProvisioningError("DISPOSABLE_DATABASE_OPT_IN_REQUIRED")

    raw_url = os.environ.get("CAMPUS_E2E_ADMIN_DATABASE_URL", "")
    if not raw_url:
        raise ProvisioningError("LOCAL_DISPOSABLE_POSTGRES_URL_REQUIRED")
    try:
        url = make_url(raw_url)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        raise ProvisioningError("INVALID_ADMIN_DATABASE_URL") from exc

    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+asyncpg")
    if (
        url.drivername != "postgresql+asyncpg"
        or url.host not in LOOPBACK_HOSTS
        or url.database != "postgres"
    ):
        raise ProvisioningError("ADMIN_DATABASE_MUST_BE_LOOPBACK_POSTGRES")
    return url


def _target_url(admin_url: URL, database_name: str) -> str:
    """Perform the target url operation."""
    return admin_url.set(database=database_name).render_as_string(hide_password=False)


async def _create_database(admin_url: URL, database_name: str, run_id: str) -> None:
    """Create database."""
    engine = create_async_engine(admin_url, pool_pre_ping=True)
    marker = f"{DATABASE_MARKER_PREFIX}{run_id}"
    created = False
    try:
        async with engine.connect() as connection:
            connection = await connection.execution_options(
                isolation_level="AUTOCOMMIT"
            )
            exists = await connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": database_name},
            )
            if exists:
                raise ProvisioningError("GENERATED_DATABASE_NAME_ALREADY_EXISTS")
            await connection.exec_driver_sql(f'CREATE DATABASE "{database_name}"')
            created = True
            await connection.exec_driver_sql(
                f"COMMENT ON DATABASE \"{database_name}\" IS '{marker}'"
            )
    except Exception:
        if created:
            async with engine.connect() as connection:
                connection = await connection.execution_options(
                    isolation_level="AUTOCOMMIT"
                )
                await connection.exec_driver_sql(
                    f'DROP DATABASE "{database_name}" WITH (FORCE)'
                )
        raise
    finally:
        await engine.dispose()


async def _drop_owned_database(
    admin_url: URL,
    database_name: str,
    run_id: str,
    *,
    created_in_this_process: bool = False,
) -> bool:
    """Perform the drop owned database operation."""
    engine = create_async_engine(admin_url, pool_pre_ping=True)
    expected_marker = f"{DATABASE_MARKER_PREFIX}{run_id}"
    try:
        async with engine.connect() as connection:
            connection = await connection.execution_options(
                isolation_level="AUTOCOMMIT"
            )
            marker = await connection.scalar(
                text(
                    "SELECT shobj_description(oid, 'pg_database') "
                    "FROM pg_database WHERE datname = :name"
                ),
                {"name": database_name},
            )
            if marker is None and not created_in_this_process:
                return False
            if not created_in_this_process and marker != expected_marker:
                raise ProvisioningError("DATABASE_OWNERSHIP_MARKER_MISMATCH")
            if created_in_this_process and marker not in {None, expected_marker}:
                raise ProvisioningError("DATABASE_OWNERSHIP_MARKER_MISMATCH")
            await connection.exec_driver_sql(
                f'DROP DATABASE "{database_name}" WITH (FORCE)'
            )
            return True
    finally:
        await engine.dispose()


def _run_migrations(database_url: str) -> None:
    """Perform the run migrations operation."""
    workdir = os.environ.get("CAMPUS_E2E_WORKDIR", "")
    if not workdir or not Path(workdir).is_dir():
        raise ProvisioningError("ISOLATED_WORK_DIRECTORY_REQUIRED")

    env = os.environ.copy()
    env.update(
        APP_ENV="testing",
        APP_COMPONENT="api",
        DATABASE_URL=database_url,
        TEST_DATABASE_URL=database_url,
        MIGRATION_MODE="postgres",
        FIREBASE_COMPATIBILITY_ROUTES_ENABLED="false",
        USE_FIREBASE_EMULATORS="false",
        PYTHONPATH=str(BACKEND_ROOT),
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(BACKEND_ROOT / "alembic.ini"),
            "upgrade",
            "head",
        ],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise ProvisioningError("ALEMBIC_UPGRADE_FAILED")


async def _verify_auth_logins(
    credentials: dict[str, tuple[str, str]],
    expected: dict[str, Any],
) -> None:
    """Perform the verify auth logins operation."""
    from app.main import app  # pylint: disable=import-outside-toplevel

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://campusloop-e2e.invalid",
    ) as client:
        for role, (email, password) in credentials.items():
            response = await client.post(
                "/api/v1/auth-v2/login",
                json={"email": email, "password": password},
            )
            if response.status_code != 200:
                raise ProvisioningError(
                    f"AUTH_V2_LOGIN_VERIFICATION_FAILED_{response.status_code}"
                )
            profile = response.json().get("profile", {})
            account = expected["accounts"][role]
            if (
                profile.get("id") != account["id"]
                or profile.get("role") != role.upper()
                or profile.get("campus_id") != expected["campus_id"]
            ):
                raise ProvisioningError("AUTH_V2_ROLE_OR_CAMPUS_VERIFICATION_FAILED")


async def provision(run_id: str) -> dict[str, Any]:
    """Perform the provision operation."""
    database_name = _run_id_name(run_id)
    admin_url = _admin_url()
    target_url = _target_url(admin_url, database_name)
    created = False
    try:
        await _create_database(admin_url, database_name, run_id)
        created = True
        _run_migrations(target_url)

        os.environ.update(
            APP_ENV="testing",
            APP_COMPONENT="api",
            DATABASE_URL=target_url,
            TEST_DATABASE_URL=target_url,
            CAMPUS_E2E_DATABASE_URL=target_url,
            CAMPUS_E2E_RUN_ID=run_id,
            CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE="1",
            MIGRATION_MODE="postgres",
            AUTH_V2_ENABLED="true",
            FIREBASE_COMPATIBILITY_ROUTES_ENABLED="false",
            USE_FIREBASE_EMULATORS="false",
        )
        from seed_campus_e2e_admin import (  # pylint: disable=import-outside-toplevel
            seed_roles,
        )

        seeded = await seed_roles()
        credentials = {
            role: (
                os.environ[f"CAMPUS_E2E_{role.upper()}_EMAIL"],
                os.environ[f"CAMPUS_E2E_{role.upper()}_PASSWORD"],
            )
            for role in ("admin", "faculty", "staff", "student")
        }
        await _verify_auth_logins(credentials, seeded)
        return {
            "run_id": run_id,
            "database_name": database_name,
            "campus_id": seeded["campus_id"],
            "accounts": seeded["accounts"],
            "login_verified": True,
        }
    except Exception:
        if created:
            await _drop_owned_database(
                admin_url,
                database_name,
                run_id,
                created_in_this_process=True,
            )
        raise


async def cleanup(run_id: str) -> dict[str, Any]:
    """Perform the cleanup operation."""
    database_name = _run_id_name(run_id)
    dropped = await _drop_owned_database(_admin_url(), database_name, run_id)
    return {"run_id": run_id, "database_name": database_name, "dropped": dropped}


def main() -> int:
    """Perform the main operation."""
    if len(sys.argv) != 3 or sys.argv[1] not in {"provision", "cleanup"}:
        print(json.dumps({"error": "INVALID_COMMAND"}))
        return 2
    command, run_id = sys.argv[1:]
    try:
        result = (
            asyncio.run(provision(run_id))
            if command == "provision"
            else asyncio.run(cleanup(run_id))
        )
    except ProvisioningError as exc:
        print(json.dumps({"error": exc.code}))
        return 1
    except Exception as exc:  # pylint: disable=broad-exception-caught
        print(
            json.dumps({"error": "E2E_PROVISIONING_FAILED", "type": type(exc).__name__})
        )
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
