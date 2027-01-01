"""Shared, credential-safe PostgreSQL backup and restore utilities."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import shutil
import stat
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


BACKUP_FILENAME_RE = re.compile(
    r"campusloop-[A-Za-z0-9_-]+-\d{8}T\d{12}Z-[0-9a-f]{12}\.dump\Z"
)
DATABASE_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}\Z")
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
MANIFEST_VERSION = 1
MANIFEST_SUFFIX = ".manifest.json"


class BackupError(RuntimeError):
    """Report a safe, actionable PostgreSQL backup or restore failure."""


@dataclass(frozen=True)
class PgConnection:
    """Keep PostgreSQL connection data separate from child-process arguments."""

    uri: str
    password: str | None
    database: str
    host: str | None
    port: int | None
    user: str | None = None
    query_parameters: dict[str, str] | None = None

    def child_environment(self) -> dict[str, str]:
        """Build a subprocess environment without inherited connection URLs."""
        child_env = os.environ.copy()
        for name in (
            "DATABASE_URL",
            "BACKUP_DATABASE_URL",
            "RESTORE_DATABASE_URL",
            "DEVELOPMENT_DATABASE_URL",
            "TEST_DATABASE_URL",
        ):
            child_env.pop(name, None)
        if self.password is not None:
            child_env.pop("PGPASSFILE", None)
            child_env["PGPASSWORD"] = self.password
        parameter_environment_names = {
            "application_name": "PGAPPNAME",
            "target_session_attrs": "PGTARGETSESSIONATTRS",
        }
        for name, value in (self.query_parameters or {}).items():
            environment_name = parameter_environment_names.get(
                name, "PG" + name.upper()
            )
            child_env[environment_name] = value
        return child_env

    @contextmanager
    def connection_environment(self):
        """Yield the sanitized environment used for PostgreSQL client tools."""
        yield self.child_environment()

    def cli_arguments(self) -> list[str]:
        """Return non-secret connection options for a PostgreSQL CLI command."""
        arguments: list[str] = []
        if self.host:
            arguments.extend(["--host", self.host])
        if self.port:
            arguments.extend(["--port", str(self.port)])
        if self.user:
            arguments.extend(["--username", self.user])
        arguments.extend(["--dbname", self.database])
        return arguments

    def with_database(self, database: str) -> PgConnection:
        """Copy this connection while selecting another database."""
        return PgConnection(
            uri=self.uri,
            password=self.password,
            database=database,
            host=self.host,
            port=self.port,
            user=self.user,
            query_parameters=self.query_parameters,
        )


def connection_from_environment(
    *,
    variable: str,
    required: bool = True,
    database_override: str | None = None,
) -> PgConnection | None:
    """Read one PostgreSQL URL or libpq environment and validate its options."""
    raw_url = os.environ.get(variable, "").strip()
    if not raw_url and variable == "BACKUP_DATABASE_URL":
        raw_url = os.environ.get("DATABASE_URL", "").strip()
    if not raw_url and variable == "RESTORE_DATABASE_URL":
        raise BackupError("RESTORE_DATABASE_URL must identify the recovery connection.")

    if raw_url:
        return _connection_from_url(raw_url, variable, database_override)
    return _connection_from_libpq_environment(variable, database_override, required)


def _connection_from_url(
    raw_url: str,
    variable: str,
    database_override: str | None,
) -> PgConnection:
    """Validate a PostgreSQL URL and retain only supported connection options."""
    try:
        parsed = make_url(raw_url)
    except ArgumentError as exc:
        raise BackupError(f"{variable} is not a valid PostgreSQL connection URL.") from exc
    if parsed.drivername not in {"postgresql", "postgresql+asyncpg"}:
        raise BackupError(f"{variable} must use PostgreSQL.")
    database = database_override or parsed.database
    if not database:
        raise BackupError(f"{variable} must include a database name.")
    query_parameters: dict[str, str] = {}
    supported_query_parameters = {
        "application_name",
        "connect_timeout",
        "options",
        "sslcert",
        "sslcompression",
        "sslcrl",
        "sslcrldir",
        "sslkey",
        "sslmode",
        "sslpassword",
        "sslrootcert",
        "target_session_attrs",
    }
    for name, value in parsed.query.items():
        if name not in supported_query_parameters or not isinstance(value, str):
            raise BackupError(
                f"{variable} contains an unsupported PostgreSQL connection option."
            )
        query_parameters[name] = value
    safe_url = parsed.set(
        drivername="postgresql",
        database=database,
        password=None,
    ).render_as_string(hide_password=True)
    return PgConnection(
        uri=safe_url,
        password=parsed.password,
        database=database,
        host=parsed.host,
        port=parsed.port,
        user=parsed.username,
        query_parameters=query_parameters,
    )


def _connection_from_libpq_environment(
    variable: str,
    database_override: str | None,
    required: bool,
) -> PgConnection | None:
    """Build a connection from standard PG* variables when no URL is set."""
    database = database_override or os.environ.get("PGDATABASE")
    if not database:
        if required:
            raise BackupError(
                f"Set {variable} or PostgreSQL PGHOST/PGPORT/PGUSER/PGDATABASE variables."
            )
        return None
    host = os.environ.get("PGHOST")
    try:
        port = int(os.environ["PGPORT"]) if os.environ.get("PGPORT") else None
    except ValueError as exc:
        raise BackupError("PGPORT must be an integer.") from exc
    username = os.environ.get("PGUSER")
    parts = [f"dbname={_quote_libpq_value(database)}"]
    if host:
        parts.append(f"host={_quote_libpq_value(host)}")
    if port:
        parts.append(f"port={port}")
    if username:
        parts.append(f"user={_quote_libpq_value(username)}")
    return PgConnection(
        uri=" ".join(parts),
        password=None,
        database=database,
        host=host,
        port=port,
        user=username,
        query_parameters={},
    )


def _quote_libpq_value(value: str) -> str:
    """Escape a value for inclusion in a libpq connection string."""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def find_pg_tool(name: str) -> str:
    """Resolve a PostgreSQL client executable from configuration or PATH."""
    executable = name + (".exe" if os.name == "nt" and not name.lower().endswith(".exe") else "")
    configured_dir = os.environ.get("PG_TOOLS_DIR")
    if configured_dir:
        candidate = Path(configured_dir) / executable
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(executable) or shutil.which(name)
    if found:
        return found
    raise BackupError(
        f"Could not find {name}; add PostgreSQL client tools to PATH or set PG_TOOLS_DIR."
    )


def run_tool(
    command: list[str],
    *,
    env: dict[str, str],
    label: str,
    secrets: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Run a PostgreSQL utility and redact configured secrets from failures."""
    try:
        result = subprocess.run(
            command,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise BackupError(f"Could not start {label}: {exc.strerror or 'process error'}.") from exc
    if result.returncode:
        detail = result.stderr.strip()
        for secret in secrets:
            if secret:
                detail = detail.replace(secret, "[redacted]")
        if len(detail) > 1200:
            detail = detail[:1200] + "..."
        message = f"{label} failed with exit code {result.returncode}."
        if detail:
            message += f" {detail}"
        raise BackupError(message)
    return result


def tool_major_version(name: str, *, env: dict[str, str]) -> int:
    """Return a PostgreSQL client utility's major version."""
    tool = find_pg_tool(name)
    version_env = env.copy()
    _remove_connection_credentials(version_env)
    result = run_tool(
        [tool, "--version"],
        env=version_env,
        label=f"{name} version check",
    )
    match = re.search(r"\b(\d+)\.\d+(?:\.\d+)?\b", result.stdout)
    if not match:
        raise BackupError(f"Could not determine the major version of {name}.")
    return int(match.group(1))


def _remove_connection_credentials(environment: dict[str, str]) -> None:
    """Remove database URLs and password variables from a child environment."""
    for name in (
        "DATABASE_URL",
        "BACKUP_DATABASE_URL",
        "RESTORE_DATABASE_URL",
        "DEVELOPMENT_DATABASE_URL",
        "TEST_DATABASE_URL",
        "PGPASSWORD",
        "PGPASSFILE",
    ):
        environment.pop(name, None)


def psql_json(connection: PgConnection, query: str) -> Any:
    """Run a psql command and parse its single JSON result."""
    tool = find_pg_tool("psql")
    with connection.connection_environment() as env:
        try:
            result = run_tool(
                [
                    tool,
                    "--no-password",
                    "--no-psqlrc",
                    "--tuples-only",
                    "--no-align",
                    "--set",
                    "ON_ERROR_STOP=1",
                    *connection.cli_arguments(),
                    "--command",
                    query,
                ],
                env=env,
                label="PostgreSQL query",
                secrets=(connection.password or "",),
            )
        except BackupError as exc:
            passfile = env.get("PGPASSFILE")
            password_configured = bool(
                connection.password
                and env.get("PGPASSWORD") == connection.password
            )
            raise BackupError(
                f"{exc} Explicit password environment configured={password_configured}, "
                f"password-file configured={bool(passfile)}."
            ) from exc
    try:
        return json.loads(result.stdout.strip())
    except json.JSONDecodeError as exc:
        raise BackupError("PostgreSQL returned an unreadable metadata response.") from exc


def get_database_metadata(connection: PgConnection) -> dict[str, Any]:
    """Collect and validate database identity and migration revision metadata."""
    query = """
        SELECT json_build_object(
            'database_name', current_database(),
            'postgresql_version', current_setting('server_version'),
            'schemas', COALESCE((
                SELECT array_agg(nspname ORDER BY nspname)
                FROM pg_namespace
                WHERE nspname <> 'information_schema'
                  AND nspname NOT LIKE 'pg_%'
            ), ARRAY[]::text[]),
            'alembic_table_present', to_regclass('alembic_version') IS NOT NULL
        )::text
    """
    metadata = psql_json(connection, query)
    if not isinstance(metadata, dict) or metadata.get("database_name") != connection.database:
        raise BackupError("The connected database did not match the configured database.")
    if not isinstance(metadata.get("postgresql_version"), str):
        raise BackupError("PostgreSQL did not report a server version.")
    if metadata.get("alembic_table_present"):
        revision_query = """
            SELECT to_json(string_agg(version_num, ',' ORDER BY version_num))::text
            FROM alembic_version
        """
        metadata["alembic_revision"] = psql_json(connection, revision_query)
    else:
        metadata["alembic_revision"] = None
    metadata.pop("alembic_table_present", None)
    return metadata


def server_major_version(version: str) -> int:
    """Extract the major version from PostgreSQL's server version string."""
    match = re.match(r"\s*(\d+)", version)
    if not match:
        raise BackupError("Could not determine the PostgreSQL server major version.")
    return int(match.group(1))


def sha256_file(path: Path) -> str:
    """Calculate a file's SHA-256 digest without loading it all into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_path(archive_path: Path) -> Path:
    """Return the sidecar manifest path associated with a backup archive."""
    return archive_path.with_name(archive_path.name + MANIFEST_SUFFIX)


def write_private_file(path: Path, content: bytes) -> None:
    """Create a new mode-0600 file and durably write its contents."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
    except Exception:
        try:
            path.unlink()
        except OSError:
            pass
        raise


def publish_without_overwrite(source: Path, destination: Path) -> None:
    """Publish a file by hard link without replacing an existing destination."""
    try:
        os.link(source, destination)
    except FileExistsError as exc:
        raise BackupError(
            f"Refusing to overwrite existing file: {destination.name}"
        ) from exc
    except OSError as exc:
        raise BackupError(
            f"Could not publish backup file {destination.name}: {exc.strerror}."
        ) from exc


def parse_utc_timestamp(value: Any) -> datetime:
    """Parse an aware ISO timestamp and normalize it to UTC."""
    if not isinstance(value, str):
        raise BackupError("Backup manifest creation timestamp is invalid.")
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BackupError("Backup manifest creation timestamp is invalid.") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise BackupError("Backup manifest timestamp must include a timezone.")
    return timestamp.astimezone(timezone.utc)


def _read_backup_manifest(archive_path: Path) -> dict[str, Any]:
    """Read a regular, timestamped backup archive's JSON sidecar."""
    try:
        archive_mode = archive_path.lstat().st_mode
    except OSError as exc:
        raise BackupError("Backup archive is missing or unreadable.") from exc
    if not stat.S_ISREG(archive_mode):
        raise BackupError("Backup archive must be a regular, non-symlink file.")
    if not BACKUP_FILENAME_RE.fullmatch(archive_path.name):
        raise BackupError("Backup archive filename is not a recognized timestamped backup.")
    sidecar = manifest_path(archive_path)
    try:
        sidecar_mode = sidecar.lstat().st_mode
    except OSError as exc:
        raise BackupError("Backup manifest is missing or unreadable.") from exc
    if not stat.S_ISREG(sidecar_mode):
        raise BackupError("Backup manifest is missing or is not a regular file.")
    try:
        manifest = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError("Backup manifest is unreadable or malformed.") from exc
    if not isinstance(manifest, dict):
        raise BackupError("Backup manifest must be a JSON object.")
    return manifest


def _validate_manifest_fields(archive_path: Path, manifest: dict[str, Any]) -> None:
    """Validate manifest version, archive identity, format, and server version."""
    required = {
        "manifest_version",
        "backup_filename",
        "created_at_utc",
        "postgresql_version",
        "backup_format",
        "database",
        "file_size_bytes",
        "sha256",
        "alembic_revision",
    }
    if not required.issubset(manifest):
        raise BackupError("Backup manifest is missing required fields.")
    if manifest["manifest_version"] != MANIFEST_VERSION:
        raise BackupError("Backup manifest version is unsupported.")
    if manifest["backup_filename"] != archive_path.name:
        raise BackupError("Backup manifest filename does not match the archive.")
    parse_utc_timestamp(manifest["created_at_utc"])
    if manifest["backup_format"] != "postgresql-custom":
        raise BackupError("Backup manifest format is not supported.")
    if not isinstance(manifest["postgresql_version"], str):
        raise BackupError("Backup manifest PostgreSQL version is invalid.")


def _validate_manifest_database(database: Any) -> None:
    """Check that manifest database identity contains a valid name and schemas."""
    if not isinstance(database, dict):
        raise BackupError("Backup manifest database identification is invalid.")
    name = database.get("name")
    schemas = database.get("schemas")
    if not isinstance(name, str) or not DATABASE_NAME_RE.fullmatch(name):
        raise BackupError("Backup manifest database identification is invalid.")
    if not isinstance(schemas, list) or any(not isinstance(schema, str) for schema in schemas):
        raise BackupError("Backup manifest database identification is invalid.")


def _verify_archive_integrity(archive_path: Path, manifest: dict[str, Any]) -> None:
    """Compare archive size and checksum against the validated manifest."""
    file_size = manifest["file_size_bytes"]
    if (
        isinstance(file_size, bool)
        or not isinstance(file_size, int)
        or file_size <= 0
        or archive_path.stat().st_size != file_size
    ):
        raise BackupError("Backup archive size does not match its manifest.")
    checksum = manifest["sha256"]
    if not isinstance(checksum, str) or not SHA256_RE.fullmatch(checksum):
        raise BackupError("Backup manifest SHA-256 checksum is invalid.")
    if sha256_file(archive_path) != checksum:
        raise BackupError("Backup archive SHA-256 checksum does not match its manifest.")


def _verify_archive_listing(archive_path: Path) -> None:
    """Ensure pg_restore recognizes the archive's custom-format structure."""
    tool = find_pg_tool("pg_restore")
    connection_env = os.environ.copy()
    _remove_connection_credentials(connection_env)
    result = run_tool(
        [tool, "--list", str(archive_path)],
        env=connection_env,
        label="pg_restore archive verification",
    )
    if not result.stdout.strip():
        raise BackupError("pg_restore returned an empty archive listing.")


def verify_manifest_and_archive(
    archive_path: Path,
    *,
    run_archive_list: bool = True,
) -> dict[str, Any]:
    """Validate the backup sidecar, archive checksum, and optional pg_restore listing."""
    manifest = _read_backup_manifest(archive_path)
    _validate_manifest_fields(archive_path, manifest)
    _validate_manifest_database(manifest["database"])
    _verify_archive_integrity(archive_path, manifest)
    if manifest["alembic_revision"] is not None and not isinstance(
        manifest["alembic_revision"], str
    ):
        raise BackupError("Backup manifest Alembic revision is invalid.")
    if run_archive_list:
        _verify_archive_listing(archive_path)
    return manifest


def connection_identity(connection: PgConnection) -> tuple[str, int | None, str]:
    """Return a normalized host, port, and database identity tuple."""
    host = (connection.host or "").lower()
    if host == "localhost":
        host = "127.0.0.1"
    return host, connection.port or 5432, connection.database


def is_loopback_host(host: str | None) -> bool:
    """Report whether a hostname identifies the local machine."""
    if host is None or host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def ensure_destination_directory(value: str) -> Path:
    """Create and validate a private backup destination outside PGDATA."""
    raw = Path(value).expanduser()
    if raw.exists() and raw.is_symlink():
        raise BackupError("Backup destination must not be a symlink.")
    raw.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not raw.is_dir():
        raise BackupError("Backup destination must be a directory.")
    destination = raw.resolve(strict=True)
    pgdata = os.environ.get("PGDATA")
    if pgdata:
        pgdata_path = Path(pgdata).expanduser().resolve()
        if destination == pgdata_path or pgdata_path in destination.parents:
            raise BackupError("Backup destination must be outside PGDATA.")
    if (destination / "PG_VERSION").exists():
        raise BackupError("Backup destination must not be a PostgreSQL data directory.")
    return destination
