"""Provide test postgres backup tools functionality and tests."""
import hashlib
import json
import secrets
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import postgres_backup, postgres_backup_common, postgres_restore
from scripts.postgres_backup_common import BackupError, PgConnection


FIXED_TIME = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


def _backup_filename(created_at: datetime, suffix: str) -> str:
    """Perform the backup filename operation."""
    timestamp = created_at.strftime("%Y%m%dT%H%M%S%fZ")
    return f"campusloop-testdb-{timestamp}-{suffix:0>12}.dump"


def _write_pair(
    directory: Path,
    *,
    created_at: datetime,
    content: bytes = b"synthetic custom archive",
    suffix: str = "a1b2c3d4e5f6",
) -> tuple[Path, Path]:
    """Perform the write pair operation."""
    archive = directory / _backup_filename(created_at, suffix)
    archive.write_bytes(content)
    manifest = {
        "manifest_version": 1,
        "backup_filename": archive.name,
        "created_at_utc": created_at.isoformat().replace("+00:00", "Z"),
        "postgresql_version": "18.6",
        "backup_format": "postgresql-custom",
        "database": {"name": "campusloop_test", "schemas": ["public"]},
        "file_size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "alembic_revision": "20261228_0008",
    }
    sidecar = postgres_backup_common.manifest_path(archive)
    sidecar.write_text(json.dumps(manifest), encoding="utf-8")
    return archive, sidecar


def _mock_archive_listing(monkeypatch):
    """Perform the mock archive listing operation."""
    monkeypatch.setattr(postgres_backup_common, "find_pg_tool", lambda _name: "pg_restore")
    monkeypatch.setattr(
        postgres_backup_common,
        "run_tool",
        lambda command, **_kwargs: subprocess.CompletedProcess(
            command, 0, stdout="; archive entries\nTABLE DATA users\n", stderr=""
        ),
    )


def _connection(password: str | None = None) -> PgConnection:
    """Perform the connection operation."""
    return PgConnection(
        uri="postgresql://backup_user@127.0.0.1:5432/campusloop_test",
        password=password,
        database="campusloop_test",
        host="127.0.0.1",
        port=5432,
    )


def _mock_create_dependencies(monkeypatch, tmp_path, password: str):
    """Perform the mock create dependencies operation."""
    conn = _connection(password)
    monkeypatch.setattr(
        postgres_backup,
        "connection_from_environment",
        lambda **_kwargs: conn,
    )
    monkeypatch.setattr(
        postgres_backup,
        "ensure_destination_directory",
        lambda _value: tmp_path,
    )
    monkeypatch.setattr(postgres_backup, "tool_major_version", lambda *_args, **_kwargs: 18)
    monkeypatch.setattr(
        postgres_backup,
        "get_database_metadata",
        lambda _connection: {
            "database_name": "campusloop_test",
            "postgresql_version": "18.6",
            "schemas": ["public"],
            "alembic_revision": "20261228_0008",
        },
    )
    monkeypatch.setattr(postgres_backup, "find_pg_tool", lambda name: name)
    commands = []
    password_environment_values = []

    def run(command, **kwargs):
        """Perform the run operation."""
        commands.append((command, kwargs))
        if kwargs["env"].get("PGPASSWORD"):
            password_environment_values.append(kwargs["env"]["PGPASSWORD"])
        if command[0] == "pg_dump":
            Path(command[command.index("--file") + 1]).write_bytes(
                b"unit-test custom archive"
            )
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(
            command, 0, stdout="; archive entries\nTABLE DATA users\n", stderr=""
        )

    monkeypatch.setattr(postgres_backup, "run_tool", run)
    return conn, commands, password_environment_values


def test_backup_creates_verified_manifest_without_exposing_credentials(
    monkeypatch, tmp_path
):
    """Verify backup creates verified manifest without exposing credentials."""
    password = secrets.token_urlsafe(32)
    _, commands, password_environment_values = _mock_create_dependencies(
        monkeypatch, tmp_path, password
    )

    archive, sidecar, manifest = postgres_backup.create_backup(str(tmp_path))

    assert archive.is_file()
    assert sidecar.is_file()
    assert manifest["file_size_bytes"] == archive.stat().st_size
    assert manifest["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert manifest["alembic_revision"] == "20261228_0008"
    assert password not in json.dumps(manifest)
    assert all(password not in " ".join(command) for command, _ in commands)
    assert commands[0][1]["env"]["PGPASSWORD"] == password
    assert "PGPASSFILE" not in commands[0][1]["env"]
    assert password_environment_values[0] == password
    _mock_archive_listing(monkeypatch)
    assert (
        postgres_backup_common.verify_manifest_and_archive(archive)["backup_filename"]
        == archive.name
    )


def test_backup_does_not_overwrite_existing_archive(monkeypatch, tmp_path):
    """Verify backup does not overwrite existing archive."""
    password = secrets.token_urlsafe(32)
    _mock_create_dependencies(monkeypatch, tmp_path, password)
    existing, sidecar = _write_pair(tmp_path, created_at=FIXED_TIME)
    original_archive = existing.read_bytes()
    original_manifest = sidecar.read_bytes()
    source = tmp_path / "new.partial"
    source.write_bytes(b"new archive")

    with pytest.raises(BackupError, match="Refusing to overwrite"):
        postgres_backup.publish_without_overwrite(
            source,
            existing,
        )

    assert existing.read_bytes() == original_archive
    assert sidecar.read_bytes() == original_manifest


def test_backup_creation_refuses_same_timestamp_and_uuid(monkeypatch, tmp_path):
    """Verify backup creation refuses same timestamp and uuid."""
    password = secrets.token_urlsafe(32)
    _mock_create_dependencies(monkeypatch, tmp_path, password)

    class FixedDateTime(datetime):
        """Represent FixedDateTime data and behavior."""

        @classmethod
        def now(cls, tz=None):
            """Perform the now operation."""
            return cls(2026, 12, 29, 12, 0, tzinfo=tz)

    monkeypatch.setattr(postgres_backup, "datetime", FixedDateTime)
    monkeypatch.setattr(
        postgres_backup.uuid,
        "uuid4",
        lambda: SimpleNamespace(hex="0123456789ab" + "f" * 20),
    )
    first_archive, first_sidecar, _manifest = postgres_backup.create_backup(
        str(tmp_path)
    )
    archive_bytes = first_archive.read_bytes()
    sidecar_bytes = first_sidecar.read_bytes()

    with pytest.raises(BackupError, match="Refusing to overwrite"):
        postgres_backup.create_backup(str(tmp_path))

    assert first_archive.read_bytes() == archive_bytes
    assert first_sidecar.read_bytes() == sidecar_bytes
    assert len(list(tmp_path.glob("*.dump"))) == 1


def test_database_unavailable_fails_without_publishing_backup(monkeypatch, tmp_path):
    """Verify database unavailable fails without publishing backup."""
    password = secrets.token_urlsafe(32)
    _conn, _commands, _passwords = _mock_create_dependencies(monkeypatch, tmp_path, password)
    monkeypatch.setattr(
        postgres_backup,
        "get_database_metadata",
        lambda _connection: (_ for _ in ()).throw(
            BackupError("PostgreSQL query failed with exit code 2.")
        ),
    )

    with pytest.raises(BackupError, match="query failed"):
        postgres_backup.create_backup(str(tmp_path))

    assert not list(tmp_path.glob("*.dump"))
    assert not list(tmp_path.glob("*.manifest.json"))


def test_backup_requires_matching_postgresql_client_major(
    monkeypatch, tmp_path
):
    """Verify backup requires matching postgresql client major."""
    password = secrets.token_urlsafe(32)
    _conn, _commands, _passwords = _mock_create_dependencies(
        monkeypatch, tmp_path, password
    )
    monkeypatch.setattr(
        postgres_backup,
        "get_database_metadata",
        lambda _connection: {
            "database_name": "campusloop_test",
            "postgresql_version": "16.9",
            "schemas": ["public"],
            "alembic_revision": None,
        },
    )

    with pytest.raises(BackupError, match="must match"):
        postgres_backup.create_backup(str(tmp_path))

    assert not list(tmp_path.iterdir())


def test_invalid_manifest_is_rejected(tmp_path):
    """Verify invalid manifest is rejected."""
    archive = tmp_path / "invalid.dump"
    archive.write_bytes(b"not an accepted backup name")

    with pytest.raises(BackupError, match="filename"):
        postgres_backup_common.verify_manifest_and_archive(archive)


def test_checksum_mismatch_is_rejected_before_archive_listing(monkeypatch, tmp_path):
    """Verify checksum mismatch is rejected before archive listing."""
    archive, _sidecar = _write_pair(tmp_path, created_at=FIXED_TIME)
    original = archive.read_bytes()
    archive.write_bytes(b"x" + original[1:])
    monkeypatch.setattr(
        postgres_backup_common,
        "find_pg_tool",
        lambda _name: pytest.fail("Archive listing must not run after checksum mismatch."),
    )

    with pytest.raises(BackupError, match="SHA-256"):
        postgres_backup_common.verify_manifest_and_archive(archive)


def test_verify_command_checks_manifest_checksum_and_archive(monkeypatch, tmp_path, capsys):
    """Verify verify command checks manifest checksum and archive."""
    _mock_archive_listing(monkeypatch)
    archive, _sidecar = _write_pair(tmp_path, created_at=FIXED_TIME)

    result = postgres_backup.main(["verify", "--backup", str(archive)])

    assert result == 0
    assert "Backup verified:" in capsys.readouterr().out


def test_corrupt_archive_fails_archive_listing(monkeypatch, tmp_path):
    """Verify corrupt archive fails archive listing."""
    archive, _sidecar = _write_pair(
        tmp_path, created_at=FIXED_TIME, content=b"corrupt archive"
    )

    def reject_listing(command, **_kwargs):
        """Perform the reject listing operation."""
        raise BackupError("pg_restore archive verification failed with exit code 1.")

    monkeypatch.setattr(postgres_backup_common, "find_pg_tool", lambda _name: "pg_restore")
    monkeypatch.setattr(postgres_backup_common, "run_tool", reject_listing)

    with pytest.raises(BackupError, match="archive verification failed"):
        postgres_backup_common.verify_manifest_and_archive(archive)


def test_retention_dry_run_reports_old_verified_backup_without_deleting(
    monkeypatch, tmp_path, capsys
):
    """Verify retention dry run reports old verified backup without deleting."""
    _mock_archive_listing(monkeypatch)
    old_archive, old_sidecar = _write_pair(
        tmp_path, created_at=FIXED_TIME - timedelta(days=30), suffix="111111111111"
    )
    recent_archive, recent_sidecar = _write_pair(
        tmp_path, created_at=FIXED_TIME - timedelta(days=1), suffix="222222222222"
    )

    result = postgres_backup.main(
        [
            "retention",
            "--directory",
            str(tmp_path),
            "--keep-count",
            "1",
        ]
    )

    output = capsys.readouterr().out
    assert result == 0
    assert f"Would delete: {old_archive.name}" in output
    assert old_archive.exists() and old_sidecar.exists()
    assert recent_archive.exists() and recent_sidecar.exists()


def test_retention_preserves_only_verified_backup_and_never_deletes_last(
    monkeypatch, tmp_path
):
    """Verify retention preserves only verified backup and never deletes last."""
    _mock_archive_listing(monkeypatch)
    old_archive, old_sidecar = _write_pair(
        tmp_path, created_at=FIXED_TIME - timedelta(days=60), suffix="333333333333"
    )
    latest_archive, latest_sidecar = _write_pair(
        tmp_path, created_at=FIXED_TIME, suffix="444444444444"
    )
    corrupt_archive, corrupt_sidecar = _write_pair(
        tmp_path,
        created_at=FIXED_TIME - timedelta(days=90),
        content=b"corrupted after manifest",
        suffix="555555555555",
    )
    corrupt_archive.write_bytes(b"tampered")

    retained, deletions = postgres_backup.plan_retention(
        str(tmp_path), max_age_days=14, keep_count=1, now=FIXED_TIME
    )

    assert [archive for archive, _ in retained] == [latest_archive]
    assert [archive for archive, _ in deletions] == [old_archive]
    postgres_backup.apply_retention(str(tmp_path), deletions, retained)
    assert not old_archive.exists() and not old_sidecar.exists()
    assert latest_archive.exists() and latest_sidecar.exists()
    assert corrupt_archive.exists() and corrupt_sidecar.exists()

    lonely_directory = tmp_path / "lonely"
    lonely_directory.mkdir()
    lonely_archive, _lonely_sidecar = _write_pair(
        lonely_directory,
        created_at=FIXED_TIME - timedelta(days=60),
        suffix="777777777777",
    )
    only_retained, no_deletions = postgres_backup.plan_retention(
        str(lonely_directory), max_age_days=1, now=FIXED_TIME
    )
    assert len(only_retained) == 1
    assert only_retained[0][0] == lonely_archive
    assert no_deletions == []


def test_retention_does_not_follow_symlink_entries(monkeypatch, tmp_path):
    """Verify retention does not follow symlink entries."""
    class SymlinkEntry:
        """Represent SymlinkEntry data and behavior."""
        name = "campusloop-testdb-20261229T120000000000Z-666666666666.dump.manifest.json"

        def is_symlink(self):
            """Perform the is symlink operation."""
            return True

    class ScandirResult:
        """Represent ScandirResult data and behavior."""
        def __enter__(self):
            return iter([SymlinkEntry()])

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(postgres_backup.os, "scandir", lambda _directory: ScandirResult())

    retained, deletions = postgres_backup.plan_retention(
        str(tmp_path), max_age_days=1, now=FIXED_TIME
    )

    assert retained == []
    assert deletions == []


def test_restore_refuses_production_environment_before_touching_target(
    monkeypatch, tmp_path
):
    """Verify restore refuses production environment before touching target."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv(
        "RESTORE_DATABASE_URL",
        "postgresql+asyncpg://user@127.0.0.1:5432/campusloop_backup_restore",
    )
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://user@127.0.0.1:5432/campusloop_application",
    )

    with pytest.raises(BackupError, match="APP_ENV is production"):
        postgres_restore.restore_backup(
            archive_value=str(tmp_path / "missing.dump"),
            target_database="campusloop_backup_restore",
            confirmation="campusloop_backup_restore",
            target_class="disposable",
        )


def test_restore_refuses_mismatched_pg_restore_major(monkeypatch, tmp_path):
    """Verify restore refuses mismatched pg restore major."""
    archive, _sidecar = _write_pair(tmp_path, created_at=FIXED_TIME)
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv(
        "RESTORE_DATABASE_URL",
        "postgresql+asyncpg://user@127.0.0.1:5432/campusloop_backup_restore",
    )
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://user@127.0.0.1:5432/campusloop_backup_source",
    )
    monkeypatch.setattr(
        postgres_restore,
        "verify_manifest_and_archive",
        lambda _archive: {
            "postgresql_version": "16.9",
            "database": {"name": "campusloop_backup_source", "schemas": ["public"]},
        },
    )
    monkeypatch.setattr(
        postgres_restore, "tool_major_version", lambda *_args, **_kwargs: 18
    )
    monkeypatch.setattr(
        postgres_restore,
        "get_database_metadata",
        lambda *_args, **_kwargs: pytest.fail("Version mismatch must be caught first."),
    )

    with pytest.raises(BackupError, match="must match"):
        postgres_restore.restore_backup(
            archive_value=str(archive),
            target_database="campusloop_backup_restore",
            confirmation="campusloop_backup_restore",
            target_class="disposable",
        )


def test_restore_refuses_nonempty_target_without_running_restore(
    monkeypatch, tmp_path
):
    """Verify restore refuses nonempty target without running restore."""
    archive, _sidecar = _write_pair(tmp_path, created_at=FIXED_TIME)
    target_url = "postgresql+asyncpg://user@127.0.0.1:5432/campusloop_backup_restore"
    source_url = "postgresql+asyncpg://user@127.0.0.1:5432/campusloop_backup_source"
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("RESTORE_DATABASE_URL", target_url)
    monkeypatch.setenv("DATABASE_URL", source_url)
    monkeypatch.setattr(
        postgres_restore,
        "verify_manifest_and_archive",
        lambda _archive: {
            "postgresql_version": "18.6",
            "database": {"name": "campusloop_backup_source", "schemas": ["public"]},
        },
    )
    monkeypatch.setattr(postgres_restore, "tool_major_version", lambda *_args, **_kwargs: 18)
    monkeypatch.setattr(
        postgres_restore,
        "get_database_metadata",
        lambda _connection: {
            "postgresql_version": "18.6",
            "database_name": "campusloop_backup_restore",
        },
    )
    monkeypatch.setattr(
        postgres_restore,
        "psql_json",
        lambda *_args, **_kwargs: False,
    )
    monkeypatch.setattr(
        postgres_restore,
        "find_pg_tool",
        lambda _name: pytest.fail("pg_restore must not run for a non-empty target."),
    )

    with pytest.raises(BackupError, match="target is not empty"):
        postgres_restore.restore_backup(
            archive_value=str(archive),
            target_database="campusloop_backup_restore",
            confirmation="campusloop_backup_restore",
            target_class="disposable",
        )
