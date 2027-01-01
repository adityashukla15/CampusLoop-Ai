"""Validate and restore PostgreSQL archives to approved empty targets."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

if __package__:
    from .postgres_backup_common import (
        DATABASE_NAME_RE,
        BackupError,
        connection_from_environment,
        connection_identity,
        find_pg_tool,
        get_database_metadata,
        is_loopback_host,
        psql_json,
        run_tool,
        server_major_version,
        tool_major_version,
        verify_manifest_and_archive,
    )
else:
    from postgres_backup_common import (
        DATABASE_NAME_RE,
        BackupError,
        connection_from_environment,
        connection_identity,
        find_pg_tool,
        get_database_metadata,
        is_loopback_host,
        psql_json,
        run_tool,
        server_major_version,
        tool_major_version,
        verify_manifest_and_archive,
    )


EMPTY_DATABASE_QUERY = """
    SELECT to_jsonb(
        NOT EXISTS (
            SELECT 1
            FROM pg_catalog.pg_class AS relation
            JOIN pg_catalog.pg_namespace AS namespace
              ON namespace.oid = relation.relnamespace
            WHERE namespace.nspname <> 'information_schema'
              AND namespace.nspname NOT LIKE 'pg_%'
        )
        AND NOT EXISTS (
            SELECT 1
            FROM pg_catalog.pg_proc AS procedure
            JOIN pg_catalog.pg_namespace AS namespace
              ON namespace.oid = procedure.pronamespace
            WHERE namespace.nspname <> 'information_schema'
              AND namespace.nspname NOT LIKE 'pg_%'
        )
        AND NOT EXISTS (
            SELECT 1
            FROM pg_catalog.pg_type AS custom_type
            JOIN pg_catalog.pg_namespace AS namespace
              ON namespace.oid = custom_type.typnamespace
            WHERE namespace.nspname <> 'information_schema'
              AND namespace.nspname NOT LIKE 'pg_%'
              AND custom_type.typtype IN ('e', 'd')
        )
        AND NOT EXISTS (
            SELECT 1
            FROM pg_catalog.pg_namespace AS namespace
            WHERE namespace.nspname NOT IN (
                'public',
                'information_schema'
            )
              AND namespace.nspname NOT LIKE 'pg_%'
        )
    )::text
"""


def _configured_identity(variable: str):
    configured = connection_from_environment(variable=variable, required=False)
    if configured is None:
        return None
    return connection_identity(configured)


def _validate_target(
    *,
    target_database: str,
    target_class: str,
) -> None:
    if not DATABASE_NAME_RE.fullmatch(target_database):
        raise BackupError("Target database name must be a simple PostgreSQL identifier.")
    if target_database in {"postgres", "template0", "template1"}:
        raise BackupError("System and template databases cannot be restore targets.")
    confirmation = os.environ.get("APP_ENV", "").strip().lower()
    if not confirmation:
        raise BackupError("Set APP_ENV explicitly before running a restore.")
    if confirmation == "production":
        raise BackupError("Restore is refused when APP_ENV is production.")
    if target_class == "disposable" and confirmation not in {"development", "testing"}:
        raise BackupError(
            "Disposable restores require APP_ENV=development or APP_ENV=testing."
        )
    if target_class == "recovery" and confirmation not in {
        "development",
        "testing",
        "recovery",
    }:
        raise BackupError("Recovery restores require a non-production recovery environment.")

    connection = connection_from_environment(
        variable="RESTORE_DATABASE_URL",
        database_override=target_database,
    )
    if connection is None:
        raise BackupError(
            "RESTORE_DATABASE_URL must identify the target PostgreSQL server."
        )
    if target_class == "disposable" and not is_loopback_host(connection.host):
        raise BackupError("Disposable restore targets must use a loopback PostgreSQL host.")
    target_identity = connection_identity(connection)
    for variable in (
        "DATABASE_URL",
        "BACKUP_DATABASE_URL",
        "DEVELOPMENT_DATABASE_URL",
        "TEST_DATABASE_URL",
    ):
        configured_identity = _configured_identity(variable)
        if configured_identity and target_identity == configured_identity:
            raise BackupError(
                f"Restore target matches the database configured by {variable}; "
                "refusing to overwrite it."
            )


def restore_backup(
    *,
    archive_value: str,
    target_database: str,
    confirmation: str,
    target_class: str,
) -> dict[str, object]:
    """Restore a verified archive only to an approved empty recovery database."""
    if confirmation != target_database:
        raise BackupError(
            "--confirm-target must exactly match --target-database."
        )
    _validate_target(target_database=target_database, target_class=target_class)
    connection = connection_from_environment(
        variable="RESTORE_DATABASE_URL",
        database_override=target_database,
    )
    if connection is None:
        raise BackupError("A restore target connection is required.")

    archive_path = Path(archive_value).expanduser().absolute()
    if not archive_path.exists():
        raise BackupError("Backup archive does not exist.")
    manifest = verify_manifest_and_archive(archive_path)
    env = connection.child_environment()
    restore_major = tool_major_version("pg_restore", env=env)
    source_major = server_major_version(manifest["postgresql_version"])
    if restore_major != source_major:
        raise BackupError(
            "pg_restore must match the PostgreSQL major version recorded in the backup."
        )

    target_metadata = get_database_metadata(connection)
    target_major = server_major_version(target_metadata["postgresql_version"])
    if target_major < source_major:
        raise BackupError(
            "The restore target PostgreSQL major version must be the same as "
            "or newer than the backup."
        )

    empty = psql_json(connection, EMPTY_DATABASE_QUERY)
    if empty is not True:
        raise BackupError("Restore target is not empty; no changes were made.")

    pg_restore = find_pg_tool("pg_restore")
    with connection.connection_environment() as connection_env:
        run_tool(
            [
                pg_restore,
                "--no-password",
                "--exit-on-error",
                "--single-transaction",
                *connection.cli_arguments(),
                str(archive_path),
            ],
            env=connection_env,
            label="pg_restore",
            secrets=(connection.password or "",),
        )
    restored_metadata = get_database_metadata(connection)
    print(
        f"Restore completed: database={target_database}, "
        f"Alembic revision={restored_metadata.get('alembic_revision') or 'not recorded'}"
    )
    return restored_metadata


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Restore a verified PostgreSQL backup to an empty recovery database."
    )
    parser.add_argument("--backup", required=True, help="Path to a .dump and its manifest.")
    parser.add_argument("--target-database", required=True)
    parser.add_argument("--confirm-target", required=True)
    parser.add_argument(
        "--target-class",
        required=True,
        choices=("disposable", "recovery"),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse restore arguments and report refused or failed restores."""
    args = _build_parser().parse_args(argv)
    try:
        restore_backup(
            archive_value=args.backup,
            target_database=args.target_database,
            confirmation=args.confirm_target,
            target_class=args.target_class,
        )
        return 0
    except BackupError as exc:
        print(f"Restore refused or failed: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(
            f"Restore failed: {exc.strerror or 'filesystem error'}.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
