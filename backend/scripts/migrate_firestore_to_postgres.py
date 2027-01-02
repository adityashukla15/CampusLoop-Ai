"""Safely inventory or reconcile Firestore data with a test PostgreSQL target."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

# pylint: disable=wrong-import-position
from app.core.config import settings
from app.database.session import dispose_database, get_async_session_factory
from app.database.firestore import get_firestore_client
from app.migration.service import (
    inventory_firestore,
    reconcile_domain_documents,
    reconcile_firestore,
    reconcile_users,
)
from app.migration.offline_export import (
    OfflineExportError,
    load_jsonl_export,
    reconcile_jsonl_export,
    validation_report,
)
# pylint: enable=wrong-import-position


def validate_execution_target(
    app_env: str,
    database_url: str | None,
    confirmation: str | None,
    use_firebase_emulators: bool = False,
    firestore_emulator_host: str | None = None,
) -> None:
    """Require explicit confirmation and loopback test targets before import."""
    if confirmation != "1":
        raise RuntimeError(
            "Set FIRESTORE_POSTGRES_MIGRATION_CONFIRMED=1 only for an "
            "approved disposable migration."
        )
    if app_env != "testing":
        raise RuntimeError("Migration execution is restricted to APP_ENV=testing.")
    if not database_url:
        raise RuntimeError("A disposable PostgreSQL test database URL is required.")

    try:
        database = make_url(database_url)
    except (ArgumentError, ValueError) as exc:
        raise RuntimeError("The PostgreSQL migration target is invalid.") from exc
    if "test" not in (database.database or "").lower():
        raise RuntimeError("Migration execution requires a database name containing 'test'.")
    if database.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Migration execution requires a loopback PostgreSQL host.")
    validate_firestore_source(
        app_env,
        use_firebase_emulators,
        firestore_emulator_host,
    )


def validate_firestore_source(
    app_env: str,
    use_firebase_emulators: bool,
    firestore_emulator_host: str | None,
) -> None:
    """Require the Firestore emulator on a local testing environment."""
    if app_env != "testing":
        raise RuntimeError("Firestore migration commands are restricted to APP_ENV=testing.")
    if not use_firebase_emulators or not firestore_emulator_host:
        raise RuntimeError("Firestore migration commands require the Firestore emulator.")
    try:
        address = firestore_emulator_host.strip()
        parsed = urlsplit(address if "://" in address else f"//{address}")
        port = parsed.port
    except ValueError as exc:
        raise RuntimeError("The Firestore emulator address is invalid.") from exc
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"} or port is None:
        raise RuntimeError(
            "Firestore migration commands require a loopback Firestore "
            "emulator host and port."
        )


def validate_reconciliation_target(app_env: str, database_url: str | None) -> None:
    """Restrict reconciliation to a loopback PostgreSQL test database."""
    if app_env != "testing":
        raise RuntimeError("Reconciliation is restricted to APP_ENV=testing.")
    if not database_url:
        raise RuntimeError("A disposable PostgreSQL test database URL is required.")
    try:
        database = make_url(database_url)
    except (ArgumentError, ValueError) as exc:
        raise RuntimeError("The PostgreSQL reconciliation target is invalid.") from exc
    if "test" not in (database.database or "").lower():
        raise RuntimeError("Reconciliation requires a database name containing 'test'.")
    if database.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Reconciliation requires a loopback PostgreSQL host.")


def _get_firestore_client():
    return get_firestore_client()


async def run(
    execute: bool,
    reconcile: bool = False,
    reconcile_export: str | None = None,
    validate_export: str | None = None,
) -> dict:
    """Run the requested dry-run, reconciliation, or import workflow."""
    if validate_export is not None:
        export = load_jsonl_export(validate_export)
        return {
            "mode": "offline-export-validation",
            "validation": validation_report(export),
        }

    if reconcile_export is not None:
        export = load_jsonl_export(reconcile_export)
        validation = validation_report(export)
        if not validation["ready_for_reconciliation"]:
            return {
                "mode": "offline-export-reconcile",
                "executed": False,
                "validation": validation,
                "blocked_reason": "EXPORT_REQUIRES_MANUAL_REVIEW",
            }
        validate_reconciliation_target(settings.APP_ENV, settings.get_database_url())
        factory = get_async_session_factory(settings.get_database_url())
        async with factory() as session:
            return {
                "mode": "offline-export-reconcile",
                "executed": False,
                "validation": validation,
                "reconciliation": await reconcile_jsonl_export(session, export),
            }

    if execute:
        validate_execution_target(
            settings.APP_ENV,
            settings.get_database_url(),
            os.environ.get("FIRESTORE_POSTGRES_MIGRATION_CONFIRMED"),
            settings.USE_FIREBASE_EMULATORS,
            settings.FIRESTORE_EMULATOR_HOST,
        )
    elif reconcile:
        validate_reconciliation_target(settings.APP_ENV, settings.get_database_url())
    validate_firestore_source(
        settings.APP_ENV,
        settings.USE_FIREBASE_EMULATORS,
        settings.FIRESTORE_EMULATOR_HOST,
    )

    db = _get_firestore_client()
    inventory = await inventory_firestore(db)
    if not execute and not reconcile:
        return {"mode": "dry-run", "inventory": inventory, "executed": False}

    factory = get_async_session_factory(settings.get_database_url())
    async with factory() as session:
        if reconcile and not execute:
            return {
                "mode": "reconcile",
                "inventory": inventory,
                "executed": False,
                "reconciliation": await reconcile_firestore(session, db),
            }

        identity_counts = await reconcile_users(session, db)
        domain_counts = await reconcile_domain_documents(session, db)
        reconciliation = await reconcile_firestore(session, db)
        counts = {
            name: getattr(identity_counts, name) + getattr(domain_counts, name)
            for name in vars(identity_counts)
        }
    return {
        "mode": "execute",
        "inventory": inventory,
        "executed": True,
        "counts": counts,
        "reconciliation": reconciliation,
    }


def main() -> int:
    """Parse migration options and print the selected workflow's result."""
    parser = argparse.ArgumentParser(
        description="Safely inventory or execute the currently supported Firestore import.",
    )
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument(
        "--execute",
        action="store_true",
        help="Import records into an explicitly guarded disposable local PostgreSQL database.",
    )
    operation.add_argument(
        "--reconcile",
        action="store_true",
        help=(
            "Read-only source/target reconciliation; requires APP_ENV=testing "
            "and loopback test PostgreSQL."
        ),
    )
    operation.add_argument(
        "--reconcile-export",
        metavar="JSONL_PATH",
        help=(
            "Read-only reconciliation of a versioned offline JSONL export; "
            "requires APP_ENV=testing and loopback test PostgreSQL."
        ),
    )
    operation.add_argument(
        "--validate-export",
        metavar="JSONL_PATH",
        help=(
            "Validate and inventory a versioned offline JSONL export without "
            "connecting to Firebase or PostgreSQL."
        ),
    )
    args = parser.parse_args()

    try:
        report = asyncio.run(run(
            args.execute,
            args.reconcile,
            args.reconcile_export,
            args.validate_export,
        ))
        print(json.dumps(report, indent=2))
        if report.get("blocked_reason"):
            return 2
        validation = report.get("validation", {})
        if validation and not validation.get("ready_for_reconciliation", False):
            return 2
        if report.get("mode") == "offline-export-validation":
            return 0
        if report.get("counts", {}).get("errors"):
            return 1
        reconciliation = report.get("reconciliation", {})
        reconciliation_groups = (
            reconciliation.get("entities", {}),
            reconciliation.get("derived_collections", {}),
        )
        if any(
            entity.get("missing_target_records")
            or entity.get("unexpected_target_records")
            or entity.get("duplicate_records")
            or entity.get("relationship_reference_mismatches")
            or entity.get("timestamp_read_state_mismatches")
            or entity.get("record_data_mismatches")
            or entity.get("could_not_be_migrated")
            for group in reconciliation_groups
            for entity in group.values()
        ):
            return 1
        if any(reconciliation.get(key) for key in (
            "field_mismatches",
            "missing_target_records",
            "missing_source_records",
            "missing_required_fields",
            "unsupported_fields",
            "unsupported_collections",
            "unclassified_ledger_transformations",
        )):
            return 1
        return 0
    except OfflineExportError as exc:
        error = {"code": exc.code}
        if exc.line is not None:
            error["line"] = exc.line
        print(json.dumps({
            "mode": (
                "offline-export-validation"
                if "--validate-export" in sys.argv
                else "offline-export-reconcile"
            ),
            "validation": {"status": "REJECTED", "error": error},
            "error": error,
        }, indent=2))
        return 2
    finally:
        asyncio.run(dispose_database())


if __name__ == "__main__":
    raise SystemExit(main())
