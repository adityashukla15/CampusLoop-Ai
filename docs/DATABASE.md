# Database Architecture

## Current State

PostgreSQL is the persistence layer for Auth-v2 and PostgreSQL-backed application modules. Legacy Firebase compatibility and migration tooling are outside the PostgreSQL backup scope. Application database connections are configured through environment settings; do not copy production connection strings into repository files.

## PostgreSQL Foundation

The PostgreSQL stack uses:

- SQLAlchemy 2.0 async sessions and engines.
- AsyncPG with `postgresql+asyncpg://` URLs.
- Alembic migrations.
- PostgreSQL UUID values.
- UTC timezone-aware timestamps.
- PostgreSQL JSONB and arrays where the application already stores structured data.
- Partial unique indexes for duplicate queue entries and Lost & Found claims.

## Schema Groups

- Identity: `users`, `auth_sessions`, `refresh_tokens`.
- Campus: `campuses`, `campus_assignments`.
- Queues: `queues`, `queue_entries`, `queue_counters`.
- Lost & Found: `lost_found_reports`, `lost_found_images`, `lost_found_claims`, `lost_found_matches`.
- Content: `announcements`, `events`, `event_registrations`.
- Notifications: `notifications`, `user_devices`, `notification_preferences`, `notification_outbox`, `notification_deliveries`.
- Operations: `audit_logs`.

The `users.legacy_firebase_uid` column provides a reversible mapping point for the future Firestore migration. It must not be used to switch existing authentication before the first-party authentication phase.

## Local Development

Docker Compose starts a local PostgreSQL 16 service on loopback with a named
`postgres-data` volume. That volume is for local database persistence, not
backup storage. Keep connection settings in ignored local configuration or a
secret manager; do not put credentials in documentation or tracked files.

```powershell
cd C:\Users\LENOVO\CampusLoop-Ai
docker compose up -d postgres
```

## Migration Commands

From `backend`:

```powershell
cd backend
..\.venv\Scripts\python.exe -m alembic -c alembic.ini upgrade head
```

Run migrations only against the explicitly intended database. Before a
production schema migration, create and verify a database backup using the
[PostgreSQL Backup and Restore runbook](./POSTGRES_BACKUP_RESTORE.md). Use
forward migrations for schema changes; do not use Alembic downgrade as a
production rollback or database-recovery strategy.

The initial Phase 2 migration is `20261225_0002_phase2_postgresql_schema`. Its downgrade removes only PostgreSQL objects created by that migration.

## Disposable PostgreSQL Tests

Use a dedicated disposable test container, never a shared development or
production database. Do not mount the repository's persistent `postgres-data`
volume into destructive or restore tests. The backup/restore integration test
instructions are in the [backup and restore runbook](./POSTGRES_BACKUP_RESTORE.md).

The Compose service uses a persistent development volume and is not a
disposable test target. For tests, provision a separate container with
test-only credentials from a secret manager and remove only that exact
test-owned container after verification.

## Concurrency Rules

- Queue joins must lock the queue/counter row and consume a token atomically in future services.
- A partial unique index prevents duplicate active queue entries per user and queue.
- The unique queue/token index prevents duplicate token assignment.
- Event registrations use a unique event/user index and require a transaction that locks or conditionally updates the event capacity row.
- Lost & Found active claim uniqueness prevents duplicate pending/disputed claims per report and claimant.
- Notification outbox rows use claim timestamps, attempts, and fencing tokens for bounded worker retries.

## Safety

## Controlled Firestore-to-PostgreSQL migration

Identity and campus migration is available as an explicit, read-only-first CLI:

```powershell
cd backend
..\.venv\Scripts\python.exe scripts\migrate_firestore_to_postgres.py
..\.venv\Scripts\python.exe scripts\migrate_firestore_to_postgres.py --execute
```

The default command only inventories tracked collections and performs no writes.
`--execute` reconciles campuses and users, preserving Firebase UID mappings in
`users.legacy_firebase_uid`. It does not delete or overwrite Firestore data and
does not migrate queues, content, Lost & Found, events, or notifications. Those
collections remain migration-blocked until their PostgreSQL service and
compatibility tests are implemented.

Use `MIGRATION_MODE` to make cutover explicit:

- `firebase`: legacy routes remain active.
- `dual`: staged compatibility period; only features listed in
  `MIGRATION_FEATURES` may be PostgreSQL-backed.
- `postgres`: production cutover mode; `auth` must be listed.

PostgreSQL is not enabled for every feature merely by setting `AUTH_V2_ENABLED`.
The migration mode and feature list are configuration gates, not a data migration.

No live production database URL should be placed in this file or test commands. Migration and data import operations require explicit approval and a documented backup/rollback plan in later phases.
