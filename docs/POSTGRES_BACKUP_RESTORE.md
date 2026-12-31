# PostgreSQL Backup and Restore Operations

This runbook covers logical backups of one CampusLoop PostgreSQL database using
PostgreSQL custom archives (`pg_dump -Fc`). It does not configure a scheduler,
remote backup destination, or production restore automation.

## What is and is not included

Each archive contains the selected database's non-system schemas, schema
objects, and data. This includes application rows such as users and roles,
campuses and assignments, queues, Lost & Found, announcements, events,
notifications, audit records, and `alembic_version` when present.

`pg_dump` does not include PostgreSQL cluster-global roles, tablespaces, server
configuration, or data in other databases. It also does not back up ImageKit
objects, local ML artifacts, Firebase/FCM resources, SMTP configuration, or
application secrets. Record required database roles and extensions separately
in the approved infrastructure inventory; create them before a restore if the
archive refers to them.

## Client versions and connection security

The local Compose database image is PostgreSQL 16. The inspected host tooling
was PostgreSQL 18.6. `pg_dump` and `pg_restore` must match the source server's
major version. Newer clients can emit restore commands unsupported by an older
server. The restore target server must be the same major version as, or newer
than, the source archive. Prefer matching the production server major version
and rehearse upgrades separately.

Install PostgreSQL client tools (`pg_dump`, `pg_restore`, and `psql`) on the
operator host. Add their directory to `PATH` or set `PG_TOOLS_DIR`. The scripts
accept `BACKUP_DATABASE_URL` (falling back to the application's `DATABASE_URL`)
or libpq `PGHOST`, `PGPORT`, `PGUSER`, and `PGDATABASE` settings. For restore,
set `RESTORE_DATABASE_URL` to the intended recovery server. Supply secrets
through a secret manager, protected process environment, or a restrictive
PostgreSQL password file; never put passwords in command arguments, output,
manifests, or checked-in files. When a URL contains a password, the script
removes it from the libpq URI and passes it only as `PGPASSWORD` in the
PostgreSQL child process environment. If the URL omits a password, an
operator-configured `PGPASSFILE` may be used. Prefer the password-file or
secret-manager path where the platform supports it.

On POSIX systems, newly created backup directories use owner-only permissions
and archive/manifest files use mode `0600`. On Windows, use a directory whose
ACL grants access only to the backup and recovery operators. The destination
must be outside the PostgreSQL data directory and outside the database volume.

## Create and verify a backup

Run from `backend` on a host with PostgreSQL client tools. Choose an explicit
destination on storage separate from PostgreSQL; do not use Compose's
`postgres-data` volume or a container's writable layer.

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
$env:BACKUP_DATABASE_URL = $env:DATABASE_URL
$env:PG_TOOLS_DIR = "C:\Program Files\PostgreSQL\16\bin"
..\.venv\Scripts\python.exe scripts\postgres_backup.py create `
  --destination E:\campusloop-backups
```

The command fails if the database cannot be queried, if `pg_dump` fails, if the
archive is empty/unreadable, or if a filename collision would overwrite an
existing file. The archive and manifest are published only after the dump,
checksum, and `pg_restore --list` checks succeed. A partial temporary file is
not a completed backup.

Verify a previously created archive at any time:

```powershell
..\.venv\Scripts\python.exe scripts\postgres_backup.py verify `
  --backup E:\campusloop-backups\<timestamped-backup>.dump
```

Verification checks the timestamped filename, manifest structure, size,
SHA-256 checksum, and readability using `pg_restore --list`. Keep the `.dump`
and matching `.dump.manifest.json` together.

## Manifest contents

The UTF-8 JSON sidecar records:

- Manifest version and archive filename.
- UTC creation timestamp.
- PostgreSQL server version and custom archive format.
- Database name and included non-system schema names (no host or credentials).
- Archive size in bytes and SHA-256 checksum.
- Current Alembic revision, or `null` when no revision table is available.

The manifest is not a substitute for checking the archive and checksum. Do not
edit a manifest to make an invalid archive appear valid.

## Retention

Retention is off unless an operator explicitly invokes the retention command.
It only considers regular, non-symlink archive/manifest pairs with recognized
filenames and valid checksums and archive listings. Partial files, malformed
manifests, symlinks, and corrupt archives are ignored and never deleted. The
newest verified backup is always retained.

First review the dry-run plan:

```powershell
..\.venv\Scripts\python.exe scripts\postgres_backup.py retention `
  --directory E:\campusloop-backups `
  --max-age-days 30 `
  --keep-count 30
```

Only after reviewing the printed filenames, explicitly apply the same policy:

```powershell
..\.venv\Scripts\python.exe scripts\postgres_backup.py retention `
  --directory E:\campusloop-backups `
  --max-age-days 30 `
  --keep-count 30 `
  --apply
```

The 30-day/30-copy values are an example for a once-daily schedule, not a
production recommendation. Select age and count from the approved RPO, expected
database growth, storage capacity, and recovery requirements. With both
limits configured, both limits are enforced. The tool does not schedule itself
or run retention automatically.

## Restore to a new recovery database

Restore is deliberately separate from backup creation. An operator must create
an empty recovery database first and configure `RESTORE_DATABASE_URL` for its
server. The restore command does not create, drop, truncate, or recreate
databases. It refuses:

- `APP_ENV=production` or an unspecified environment.
- An unconfirmed target name or a system/template database.
- A disposable target not on loopback.
- A target matching the configured application/source database.
- A target that contains user objects or is on an older PostgreSQL major
  version than the backup.
- A missing, malformed, mismatched, or unreadable archive/manifest pair.

For an explicitly disposable local target, set `APP_ENV=testing` and use a
loopback `RESTORE_DATABASE_URL`. The exact confirmation must equal the target
database name:

```powershell
$env:APP_ENV = "testing"
$env:RESTORE_DATABASE_URL = $env:DATABASE_URL
..\.venv\Scripts\python.exe scripts\postgres_restore.py `
  --backup E:\campusloop-backups\<timestamped-backup>.dump `
  --target-database campusloop_recovery_test `
  --confirm-target campusloop_recovery_test `
  --target-class disposable
```

For a recovery environment, use `--target-class recovery` and a non-production
`APP_ENV` (`recovery`, `development`, or `testing`). Never point this process at
a production-configured environment. The restore runs in one transaction with
`--exit-on-error`; it does not use `--clean` or `--create`. Ensure referenced
database roles/extensions exist and that the restore role has the required
object-creation privileges. Validate application queries and critical
relationships before changing any service connection configuration.

Do not use `alembic downgrade` as a rollback or recovery strategy. Restore a
verified archive to a separate database, validate it, and then apply any
forward migrations required by the deployed application. Keep the original
database untouched until recovery is explicitly approved.

## Recovery scenarios

### Database loss or corruption

1. Declare the incident and stop writes to the affected database when safe.
2. Select the newest verified archive that satisfies the approved recovery
   point. Confirm its manifest, SHA-256, and archive listing.
3. Provision a separate compatible PostgreSQL recovery database and required
   roles/extensions. Do not overwrite the damaged database.
4. Restore with the explicit target confirmation above.
5. Compare expected counts and important relationships; run application-level
   health and read queries against the restored database.
6. Follow the incident/change process to redirect the application only after
   validation, then monitor and retain the original database for investigation.

### Accidental row deletion

Restore the selected backup to a separate recovery database. Extract and
reconcile the affected rows using application rules and approved operator
review. Do not restore the full archive over the live database to recover a
subset of rows.

### Schema changes

Take and verify a backup before planned migrations. Test the migration against
a restored copy where practical. Alembic revision state is included when the
`alembic_version` table exists. Recover by restoring a separate copy and
applying forward migrations; do not downgrade production schemas as a recovery
mechanism.

## Frequency, RPO/RTO, and monitoring

RPO (recovery point objective) is the maximum acceptable data loss measured in
time. RTO (recovery time objective) is the maximum acceptable time to restore
service. Set both as explicit operational targets based on business impact.

Suggested planning targets—not measured guarantees—are an RPO of at most
24 hours if a successful daily backup schedule is actually configured, and an
RTO of at most 4 hours for restoration to a compatible, available PostgreSQL
environment. Neither target is achieved by this repository alone: no scheduler
or production backup service is configured, and the local restore test does
not measure an incident recovery duration. Approve targets with service owners,
then measure them in recurring restore rehearsals.

For a 24-hour RPO, schedule at least one backup per day and alert on missed or
failed runs. Take an additional verified backup before migrations and other
high-risk changes. Tighter RPOs require more frequent backups or PostgreSQL
WAL archiving/point-in-time recovery; this implementation does not configure
WAL archiving or PITR. Monitor backup age, exit status, manifest/checksum
verification, free storage, and periodic restore-test results. Route failures
to an operator-owned alert channel; no alert integration is configured here.

## Storage and deployment limitations

Local filesystem backups must be copied to storage independent of both the
database volume and its host. A local copy alone does not protect against
complete host, disk, or account loss. Keep at least one encrypted, access-
controlled off-site copy under the organization's approved storage policy.
The custom archive itself is not encrypted by these scripts; use an approved
encryption-at-rest mechanism and restrict key access and restore access.

The current Render manifest declares the API service and takes a database
connection as configuration; it does not provision a PostgreSQL service,
persistent backup disk, scheduled job, or off-site destination. Container-local
filesystems may be ephemeral and must not be treated as durable backup storage.
Use Render/managed PostgreSQL backup features or an independently managed,
persistent/off-site destination selected by the operator. No paid provider or
storage integration is added here, and scheduled backups are not active or
verified.

## Local verification

Automated tool tests cover manifest errors, checksum mismatch, corrupt archive
rejection, unavailable-database failure handling, retention dry-run and
deletion safety, overwrite refusal, and production-target refusal. The
opt-in integration test creates uniquely named databases only on a dedicated
loopback test PostgreSQL server, applies current Alembic migrations, seeds
synthetic application-model records, dumps, restores to a second empty test
database, and compares all selected model rows and Alembic revisions. Run it
only against a disposable PostgreSQL container/database; it does not clean up
or modify any other database.

```powershell
$env:APP_ENV = "testing"
$env:RUN_POSTGRES_BACKUP_RESTORE_TESTS = "1"
$env:PG_TOOLS_DIR = "C:\Program Files\PostgreSQL\16\bin"
..\.venv\Scripts\python.exe -m pytest -q `
  tests\test_postgres_backup_tools.py `
  tests\test_postgres_backup_restore_integration.py
```

Set `BACKUP_TEST_ADMIN_URL` in the process environment from a local secret
manager before running the command; do not put its connection value in shell
history, source files, or test output.

The integration test's admin database must be named
`campusloop_backup_admin_test`; the test creates two uniquely named databases
and leaves them within that disposable PostgreSQL instance. Destroy the
test-only container/cluster using its own exact identifier after the test.
