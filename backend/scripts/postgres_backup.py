"""Create and prune verified PostgreSQL backup archives."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

if __package__:
    from .postgres_backup_common import (
        BACKUP_FILENAME_RE,
        BackupError,
        connection_from_environment,
        ensure_destination_directory,
        find_pg_tool,
        get_database_metadata,
        manifest_path,
        parse_utc_timestamp,
        publish_without_overwrite,
        run_tool,
        server_major_version,
        sha256_file,
        tool_major_version,
        verify_manifest_and_archive,
        write_private_file,
    )
else:
    from postgres_backup_common import (
        BACKUP_FILENAME_RE,
        BackupError,
        connection_from_environment,
        ensure_destination_directory,
        find_pg_tool,
        get_database_metadata,
        manifest_path,
        parse_utc_timestamp,
        publish_without_overwrite,
        run_tool,
        server_major_version,
        sha256_file,
        tool_major_version,
        verify_manifest_and_archive,
        write_private_file,
    )


def _database_slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-_")
    if not slug:
        raise BackupError("Database name cannot be represented in a backup filename.")
    return slug[:48]


def create_backup(destination_value: str) -> tuple[Path, Path, dict[str, Any]]:
    """Create a verified custom-format dump and its metadata sidecar."""
    destination = ensure_destination_directory(destination_value)
    connection = connection_from_environment(variable="BACKUP_DATABASE_URL")
    if connection is None:
        raise BackupError("A PostgreSQL backup connection is required.")

    env = connection.child_environment()
    pg_dump_major = tool_major_version("pg_dump", env=env)
    metadata = get_database_metadata(connection)
    server_major = server_major_version(metadata["postgresql_version"])
    if pg_dump_major != server_major:
        raise BackupError(
            "pg_dump must match the PostgreSQL source server major version."
        )

    created_at = datetime.now(timezone.utc)
    timestamp = created_at.strftime("%Y%m%dT%H%M%S%fZ")
    filename = (
        f"campusloop-{_database_slug(metadata['database_name'])}-"
        f"{timestamp}-{uuid.uuid4().hex[:12]}.dump"
    )
    if not BACKUP_FILENAME_RE.fullmatch(filename):
        raise BackupError("Could not generate a valid backup filename.")
    archive_path = destination / filename
    sidecar_path = manifest_path(archive_path)

    temp_descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{filename}.",
        suffix=".partial",
        dir=destination,
    )
    os.close(temp_descriptor)
    temp_archive = Path(temp_name)
    temp_manifest: Path | None = None
    archive_published = False
    backup_completed = False
    try:
        temp_archive.unlink()
        pg_dump = find_pg_tool("pg_dump")
        with connection.connection_environment() as connection_env:
            run_tool(
                [
                    pg_dump,
                    "--no-password",
                    "--format=custom",
                    "--file",
                    str(temp_archive),
                    *connection.cli_arguments(),
                ],
                env=connection_env,
                label="pg_dump",
                secrets=(connection.password or "",),
            )
        if not temp_archive.is_file() or temp_archive.stat().st_size <= 0:
            raise BackupError("pg_dump did not create a non-empty backup archive.")
        if os.name != "nt":
            os.chmod(temp_archive, 0o600)

        restore_major = tool_major_version("pg_restore", env=env)
        if restore_major != server_major:
            raise BackupError(
                "pg_restore must match the PostgreSQL source server major version."
            )
        verify_output = run_tool(
            [find_pg_tool("pg_restore"), "--list", str(temp_archive)],
            env=env,
            label="pg_restore archive verification",
            secrets=(connection.password or "",),
        )
        if not verify_output.stdout.strip():
            raise BackupError("pg_restore returned an empty archive listing.")

        manifest: dict[str, Any] = {
            "manifest_version": 1,
            "backup_filename": filename,
            "created_at_utc": created_at.isoformat(timespec="microseconds").replace(
                "+00:00", "Z"
            ),
            "postgresql_version": metadata["postgresql_version"],
            "backup_format": "postgresql-custom",
            "database": {
                "name": metadata["database_name"],
                "schemas": metadata["schemas"],
            },
            "file_size_bytes": temp_archive.stat().st_size,
            "sha256": sha256_file(temp_archive),
            "alembic_revision": metadata["alembic_revision"],
        }
        manifest_bytes = (
            json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
        ).encode("utf-8")
        temp_manifest = destination / f".{filename}.{uuid.uuid4().hex}.manifest.partial"
        write_private_file(temp_manifest, manifest_bytes)

        publish_without_overwrite(temp_archive, archive_path)
        archive_published = True
        publish_without_overwrite(temp_manifest, sidecar_path)
        backup_completed = True
        return archive_path, sidecar_path, manifest
    except OSError as exc:
        raise BackupError(
            f"Backup filesystem operation failed: {exc.strerror or 'I/O error'}."
        ) from exc
    finally:
        for temporary in (temp_archive, temp_manifest):
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        if archive_published and not backup_completed:
            try:
                archive_path.unlink()
            except OSError:
                pass


def _regular_sidecar_pair(directory: Path, entry: os.DirEntry[str]) -> tuple[Path, Path] | None:
    name = entry.name
    if not name.endswith(".dump.manifest.json") or entry.is_symlink():
        return None
    sidecar = directory / name
    try:
        if not entry.is_file(follow_symlinks=False):
            return None
        archive = directory / name.removesuffix(".manifest.json")
        if archive.parent != directory or archive.is_symlink() or not archive.is_file():
            return None
    except OSError:
        return None
    return archive, sidecar


def plan_retention(
    directory_value: str,
    *,
    max_age_days: int | None = None,
    keep_count: int | None = None,
    now: datetime | None = None,
) -> tuple[list[tuple[Path, Path]], list[tuple[Path, Path]]]:
    """Select verified backup pairs to retain or delete under retention rules."""
    if max_age_days is None and keep_count is None:
        raise BackupError("Retention requires --max-age-days, --keep-count, or both.")
    if max_age_days is not None and max_age_days < 1:
        raise BackupError("--max-age-days must be at least 1.")
    if keep_count is not None and keep_count < 1:
        raise BackupError("--keep-count must be at least 1.")

    raw_directory = Path(directory_value).expanduser()
    if raw_directory.is_symlink() or not raw_directory.is_dir():
        raise BackupError("Retention directory must be an existing, non-symlink directory.")
    directory = raw_directory.resolve(strict=True)

    valid: list[tuple[datetime, Path, Path]] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            pair = _regular_sidecar_pair(directory, entry)
            if pair is None:
                continue
            archive, sidecar = pair
            if not BACKUP_FILENAME_RE.fullmatch(archive.name):
                continue
            try:
                manifest = verify_manifest_and_archive(archive)
                created_at = parse_utc_timestamp(manifest["created_at_utc"])
            except BackupError:
                continue
            valid.append((created_at, archive, sidecar))

    valid.sort(key=lambda item: item[0], reverse=True)
    current_time = now or datetime.now(timezone.utc)
    keep: set[Path] = {archive for _, archive, _ in valid}
    if keep_count is not None:
        keep.intersection_update(
            archive for _, archive, _ in valid[: max(1, keep_count)]
        )
    if max_age_days is not None:
        cutoff = current_time - timedelta(days=max_age_days)
        keep.intersection_update(
            archive for created_at, archive, _ in valid if created_at >= cutoff
        )
    if valid:
        keep.add(valid[0][1])

    deletions = [
        (archive, sidecar)
        for _, archive, sidecar in valid
        if archive not in keep
    ]
    retained = [
        (archive, sidecar)
        for _, archive, sidecar in valid
        if archive in keep
    ]
    return retained, deletions


def apply_retention(
    directory_value: str,
    deletions: list[tuple[Path, Path]],
    retained: list[tuple[Path, Path]],
) -> None:
    """Revalidate and remove only backup pairs with a verified survivor."""
    raw_directory = Path(directory_value).expanduser()
    if raw_directory.is_symlink() or not raw_directory.is_dir():
        raise BackupError("Retention directory must be an existing, non-symlink directory.")
    directory = raw_directory.resolve(strict=True)
    if deletions and not retained:
        raise BackupError("Refusing to delete the only verified backup.")

    verified_retained = 0
    for archive, sidecar in retained:
        if archive.parent != directory or sidecar != manifest_path(archive):
            raise BackupError("Retention candidate is outside the configured backup directory.")
        verify_manifest_and_archive(archive)
        verified_retained += 1
    if deletions and verified_retained == 0:
        raise BackupError("Refusing to delete backups without a verified survivor.")

    for archive, sidecar in deletions:
        if archive.parent != directory or sidecar != manifest_path(archive):
            raise BackupError("Retention candidate is outside the configured backup directory.")
        verify_manifest_and_archive(archive)
    for archive, sidecar in deletions:
        archive.unlink()
        sidecar.unlink()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create and verify PostgreSQL custom-format backups."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create", help="Create one timestamped backup.")
    create.add_argument("--destination", required=True)

    retention = commands.add_parser(
        "retention", help="Plan or apply deletion of verified backup pairs."
    )
    retention.add_argument("--directory", required=True)
    retention.add_argument("--max-age-days", type=int)
    retention.add_argument("--keep-count", type=int)
    retention.add_argument(
        "--apply",
        action="store_true",
        help="Perform the displayed deletions; default is dry-run.",
    )

    verify = commands.add_parser(
        "verify", help="Validate a backup manifest, checksum, and archive listing."
    )
    verify.add_argument("--backup", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse backup and retention arguments and report operational failures."""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "create":
            archive, sidecar, manifest = create_backup(args.destination)
            print(f"Backup created: {archive}")
            print(f"Manifest: {sidecar}")
            print(f"SHA-256: {manifest['sha256']}")
            return 0
        if args.command == "verify":
            archive = Path(args.backup).expanduser().absolute()
            manifest = verify_manifest_and_archive(archive)
            print(
                f"Backup verified: {archive.name}; "
                f"database={manifest['database']['name']}; "
                f"Alembic revision={manifest['alembic_revision'] or 'not recorded'}"
            )
            return 0

        retained, deletions = plan_retention(
            args.directory,
            max_age_days=args.max_age_days,
            keep_count=args.keep_count,
        )
        if deletions:
            for archive, _ in deletions:
                print(f"Would delete: {archive.name}")
        else:
            print("No verified backups qualify for retention deletion.")
        print(f"Verified backups retained: {len(retained)}")
        if args.apply:
            print("Applying the verified retention plan.")
            apply_retention(args.directory, deletions, retained)
            print(f"Verified backup pairs deleted: {len(deletions)}")
        return 0
    except BackupError as exc:
        print(f"Backup operation failed: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(
            f"Backup operation failed: {exc.strerror or 'filesystem error'}.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
