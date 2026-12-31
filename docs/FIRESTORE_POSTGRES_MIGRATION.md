# Firestore to PostgreSQL Migration Runbook

## Status

The importer and reconciliation command cover the entity mappings listed below, but this is not evidence of complete application-data parity or production readiness. The offline JSONL adapter is locally tested against synthetic fixtures on disposable PostgreSQL 16; no authorized source export was supplied. No production source or target was accessed.

## Safety and execution guards

- Every CLI mode requires `APP_ENV=testing`. Emulator-backed modes additionally require `USE_FIREBASE_EMULATORS=true` and `FIRESTORE_EMULATOR_HOST` pointing to a loopback emulator host and port.
- Dry-run is the default. It reads emulator collections for inventory and performs no PostgreSQL writes or database connection.
- `--execute` additionally requires `FIRESTORE_POSTGRES_MIGRATION_CONFIRMED=1`, a PostgreSQL database name containing `test`, and a loopback PostgreSQL host.
- `--reconcile` is read-only and requires a loopback PostgreSQL database name containing `test`.
- `--reconcile-export PATH` is read-only, requires `APP_ENV=testing` and a loopback PostgreSQL database name containing `test`, and does not create a Firebase client or require emulator configuration.
- These guards are defense in depth, not a substitute for isolated test credentials and network controls. Never set the emulator host to a production Firebase endpoint.
- Apply Alembic migrations to the disposable target before executing or reconciling.

## Offline JSONL export reconciliation

The offline adapter supports only one regular `.jsonl` file in the versioned UTF-8 JSON Lines format `campusloop.firestore-jsonl`, version `1`. It does **not** read native Firestore managed-export bundles/protobuf, an Admin SDK snapshot/object, directory layouts, sidecars, or connect to Firebase. No Firestore-to-JSONL converter is included. An authorized operator must prepare the custom JSONL snapshot using a separately reviewed offline conversion step; the validator cannot verify export origin, authorization, or sanitization.

The first non-blank line is a manifest with exactly these keys:

```json
{"record_type":"manifest","format":"campusloop.firestore-jsonl","version":1,"complete":true,"document_count":3,"collection_counts":{"users":1,"events":1,"events/event-placeholder/registrations":1}}
```

This is a compact format illustration only; a reconciliation-ready manifest must also include the complete inventory entries described below.

Each later non-blank line is a document record:

```json
{"record_type":"document","collection":"users","document_id":"source-user-id","fields":{"role":"STUDENT","status":"ACTIVE"},"update_time":"2026-01-05T09:00:00Z"}
{"record_type":"document","collection":"events","document_id":"event-placeholder","fields":{"title":"Synthetic event"}}
{"record_type":"document","collection":"events/event-placeholder/registrations","document_id":"source-user-id","fields":{"registeredAt":"2026-01-04T09:00:00-05:00"}}
```

`collection` is the full Firestore collection path (including parent document IDs for nested collections); `document_id` is the final path segment; and `fields` is a JSON object preserving map/list nesting, array order, explicit `null`, booleans, finite numbers, and strings. Missing keys remain missing and are not rewritten as `null`. Document IDs may repeat in different collection paths but not twice in the same path. The importer aliases are also checked for ambiguous duplicate identities. Every nested collection inventory path must have its parent document in the snapshot, including zero-document nested paths.

The manifest must enumerate every discovered collection and include an explicit zero count for each known importer collection/alias group that is absent. It must include `eventRegistrations` as a zero-count inventory entry if there are no nested event registration paths, and include `campus_codes` and `queue_active_entries` (zero if empty). `lostFoundImages` is a derived importer inventory name, not a required raw source collection; image metadata is derived from embedded report fields. Missing known inventory entries and unknown/unsupported collections appear in the validation report and block database reconciliation until reviewed. Unknown collection rows are not discarded.

`update_time` and fields whose keys end in `At`, `_at`, `Timestamp`, `_timestamp`, or equal `timestamp` must be ISO-8601 timestamp strings or `null`. Offset timestamps normalize to UTC; naive timestamps are interpreted as UTC. Business date fields such as `lostFoundDate` remain strings. The accepted value types are only JSON null, boolean, finite number, string, array, and map. Native Firestore `DocumentReference`, bytes, and GeoPoint values are not accepted. The reserved `{"$firestoreType": ...}` marker is rejected rather than stringified or silently flattened. Current relationship fields must be converted to the source document ID expected by the mapping, and only when that conversion is unambiguous; otherwise stop and resolve the mapping rather than dropping the reference. Duplicate JSON object keys, malformed/truncated UTF-8/JSONL, wrong file types, invalid paths/IDs/timestamps, missing manifest/count metadata, and orphaned nested collections fail validation with a code and line where available. Flat `eventRegistrations` document rows are rejected; actual rows must be nested below their event.

### Preparing an approved export

1. Obtain the export only through an authorized, non-production process. Record its origin, approval, acquisition time, and sanitization procedure outside this CLI. Do not generate or fetch a production export as part of this workflow.
2. Convert offline to the exact single-file JSONL schema above. Deterministically sort records by full collection path and document ID; preserve original IDs, nested maps, arrays, explicit `null`, and string values; serialize timestamps as ISO-8601 UTC strings; and emit exactly one document row per source document. Do not use a generic `default=str` serializer for Firestore special values.
3. Keep `document_id` separate from `collection`. Encode nested collections using the complete path, e.g. `events/{eventId}/registrations`; preserve relationship fields as strings only when that is their source representation or an approved explicit conversion. Do not merge aliases, infer references, guess missing values, or alter IDs.
4. Exclude secrets only under an approved sanitization policy. Preserve an access-controlled source-to-sanitized mapping if stable pseudonymization is required, apply it consistently to source and target snapshots, and record which comparisons no longer represent original values. The JSONL file itself remains sensitive even though reports redact values.
5. Include every discovered collection, including unknown and empty collections, in `collection_counts`. Include explicit zero-count known collection aliases as described above. `complete: true` and matching counts are assertions by the conversion process, not independent proof that the source project was fully enumerated.

Run the database-free validation first. It emits JSON with the source SHA-256, byte size, collection classifications, inventory gaps, and unsupported collections; it does not prove origin/sanitization. A non-zero exit or `ready_for_reconciliation: false` is a hard stop:

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
python scripts/migrate_firestore_to_postgres.py --validate-export C:\secure\approved\firestore-snapshot.jsonl |
    Out-File -Encoding utf8 -NoClobber validation-report.json
if ($LASTEXITCODE -ne 0) { throw "Export validation requires review; do not reconcile." }
```

Only after validation exits successfully, configure `APP_ENV=testing` and a securely supplied `TEST_DATABASE_URL` for a fresh, disposable loopback PostgreSQL 16 target at the current Alembic head, then run reconciliation to a new report path:

```powershell
python scripts/migrate_firestore_to_postgres.py --reconcile-export C:\secure\approved\firestore-snapshot.jsonl |
    Out-File -Encoding utf8 -NoClobber reconciliation-report.json
if ($LASTEXITCODE -ne 0) { throw "Reconciliation found discrepancies; review the report." }
```

Reconciliation repeats validation and refuses to connect to PostgreSQL when inventory gaps or unsupported collections remain. It makes no Firebase connection and performs no PostgreSQL writes. Use only a fresh target or independently account for unrelated target rows. The report records the source checksum and target Alembic revision, and includes collection counts/classifications, source/target count findings, missing and unexpected records, required-field failures, unsupported collections/fields, hashed reference differences, field mismatches, and the transformation policy. Discrepancies carry redacted expected/actual values, an `intentional` flag, and a `manual_intervention_required` flag. Source IDs are hashed; collection-path parent IDs are redacted; values are emitted only for a narrow set of non-sensitive enum-like fields and otherwise redacted. Keep the export and report access-controlled.

Mismatch categories include `MISSING_REQUIRED_FIELD`, `UNSUPPORTED_COLLECTION`, `UNSUPPORTED_SOURCE_FIELD`, `VALUE_MISMATCH`, `NORMALIZATION_MISMATCH`, `TIMESTAMP_MISMATCH`, `UNRESOLVED_REFERENCE`, `RELATIONSHIP_MISMATCH`, `UNEXPECTED_TARGET_FIELD`, and `AMBIGUOUS_SOURCE_FIELD_ALIAS`. Duplicate source identities are rejected during input validation rather than returned as an accepted report. A non-zero CLI result indicates mismatches, unsupported source data, incomplete mappings, or failed migration records. It is not a cutover decision.

Known transformation rules are emitted individually with their approval status. Examples include `photoURL` aliases; Firestore identity to target UUID through the ledger; signed image URL query/fragment removal; `PROCESSING`/stale outbox claim normalization; password recovery instead of Firebase password-hash migration; audit-only campus assignment history; hashed device-token comparison; and timestamp normalization to UTC. Statuses such as `manual_review`, `manual_cutover_approval`, and `user_action_required` require owner approval; a known rule does not automatically make a mismatch acceptable.

## Dry-run inventory

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
$env:APP_ENV="testing"
$env:USE_FIREBASE_EMULATORS="true"
$env:FIRESTORE_EMULATOR_HOST="127.0.0.1:8080"
python scripts/migrate_firestore_to_postgres.py
```

This reports source inventory only. It still reads Firestore, so point it exclusively at a local emulator with synthetic data.

## Supported mappings

The importer currently processes:

- Campuses and users, including Firebase UID, role, status, timestamps, and campus ownership.
- Queues, queue counters, and queue entries.
- Lost & Found reports, claims, matches, and image metadata embedded in report images.
- Announcements and events, including nested `events/{eventId}/registrations/{uid}` registrations.
- Notifications with read state and `readAt`.
- Notification preferences, user devices, outbox records, and delivery records.
- Firestore audit history from `audit_logs`, `campus_assignment_audit`, `queue_audit_logs`, `lost_found_audit_logs`, `event_audit_logs`, and `announcement_audit_logs`, stored in `audit_logs` with unique source collection/document identity.

It maps source UIDs and campus references through the migration mappings and records source/target checksums and transformation codes in `firestore_migration_documents`. Duplicate source IDs across aliases and ambiguous source identity values are reported as failed records rather than silently selected.

### Source-to-target mapping inventory

The importer maps the declared source collections below. `FirestoreMigrationDocument` records each source collection/document pair and generated PostgreSQL target ID; source IDs are not generally reused as PostgreSQL UUID primary keys. `MIGRATED` and `DERIVED` describe code paths only, not verified coverage of a deployed Firestore project.

| Source collection | Target PostgreSQL model/table | Transformation | Relationship handling | Migration status |
|---|---|---|---|---|
| `campuses` | `Campus` / `campuses` | Normalizes nested address/contact fields; datetimes become UTC; source ID is ledger-mapped to generated UUID. `code` is unique. | Source campus IDs resolve through the ledger for user, queue, content, and audit references. | MIGRATED |
| `users` | `User` / `users` | Firebase document UID is stored as `legacy_firebase_uid`; email is trimmed/lowercased; role/status are uppercased enums; `year` is integer-validated; `photoURL`, `photoUrl`, and `photo_url` map to `photo_url`. Auth passwords are not present in the profile document and are not imported. | `campusId` resolves to `User.campus_id`; missing non-null campus mapping fails that record. Current membership is represented on `users`, not as an imported `CampusAssignment` history row. | MIGRATED |
| `queues` | `Queue` / `queues` | Maps settings, active/paused state, and timestamps; absent optional service/capacity values use model defaults. | `campusId` must resolve to an imported campus. | MIGRATED |
| `queue_counters`, `queueCounters` | `QueueCounter` / `queue_counters` | Source counter key/`queueId` maps to the queue UUID primary key. `next_token` is advanced above the largest imported token; waiting/serving counts are rebuilt from entries. | Counter belongs to the mapped queue; source count differences are recorded and reconciled. | MIGRATED |
| `queue_entries`, `queueEntries` | `QueueEntry` / `queue_entries` | Source entry ID is ledger-mapped to generated UUID; token/status and timing/ML fields are validated; missing join-hour/day fields derive from `joinedAt` in UTC. | Queue and user IDs must resolve; optional source campus must match queue campus. Duplicate queue tokens or active queue/user pairs fail. | MIGRATED |
| `lost_found_reports`, `lostFoundReports` | `LostFoundReport` / `lost_found_reports` | Normalizes report type/category/status, date, characteristics, and timestamps. Embedded `images` are separately projected to image rows. | Campus and reporter must resolve. Malformed image lists fail the report. | MIGRATED |
| `lost_found_claims`, `lostFoundClaims` | `LostFoundClaim` / `lost_found_claims` | Normalizes status and timestamps; optional evidence defaults to `{}`; reviewer fields map when present. | Report, claimant, campus, and optional reviewer must resolve; claim campus must equal report campus. | MIGRATED |
| `lost_found_matches`, `lostFoundMatches` | `LostFoundMatch` / `lost_found_matches` | Validates finite scores in `[0,1]`, factors, and explanation. Source pair IDs are ledger-mapped to generated UUID. | Both distinct reports must resolve and belong to the same campus. | MIGRATED |
| `lostFoundImages` (derived from `lost_found_reports[*].images`) | `LostFoundImage` / `lost_found_images` | Embedded image ID is retained in `source_image_id`; missing IDs use positional `#index`. Provider ID, file metadata, uploader, and upload time map. Query strings and fragments are stripped from `source_url`; no image binary is copied. | Parent report must resolve; optional uploader must resolve. Duplicate provider/image IDs fail constraints. | DERIVED |
| `announcements` | `Announcement` / `announcements` | Maps title/body, category/priority/status, target roles, publication/expiry, and timestamps; enum and role lists are validated. | Campus and creator must resolve; optional editor must resolve. | MIGRATED |
| `events` | `Event` / `events` | Maps event fields, capacity, role targets, status, and timestamps; registered count is reconciled to registrations. | Campus and creator must resolve. | MIGRATED |
| `events/{eventId}/registrations/{uid}` (inventoried as `eventRegistrations`) | `EventRegistration` / `event_registrations` | Composite source ID `eventId/uid` maps to generated UUID; cancellation aliases normalize; `registeredAt` is required. | Parent event and user must resolve; optional campus must match event campus. Event registered count is rebuilt from active registrations. | MIGRATED |
| `notifications` | `Notification` / `notifications` | Maps type/title/body/data, read state, `readAt`, and timestamps. Generates a deterministic migration `event_key` from a source-identity hash. | User resolves from user fields or, when absent, source document ID. | MIGRATED |
| `notification_preferences`, `notificationPreferences` | `NotificationPreferences` / `notification_preferences` | Maps push and per-type preferences; missing `createdAt` derives from `updatedAt`; `updatedAt` is required. | User resolves from user fields or source document ID; one preferences row per user. | MIGRATED |
| `user_devices`, `notificationDevices` | `UserDevice` / `user_devices` | Token is hashed and encrypted with the configured device-token key; plaintext is not stored. Platform, active state, last-seen and timestamps map. | User must resolve; token hash is unique. | MIGRATED |
| `notification_outbox`, `notificationOutbox` | `NotificationOutbox` / `notification_outbox` | Maps attempts, limits, retry time, sent time, and fence value. `PROCESSING` maps to unclaimed `PENDING`; attempts, retry schedule, and fence are retained, and the ledger records `PROCESSING_OUTBOX_REQUEUED_FOR_POSTGRES`. Source claim tokens are never copied. | Source notification must resolve; one operational outbox row per notification. Requeue is at-least-once and can duplicate an in-flight legacy delivery. | MIGRATED |
| `notification_deliveries`, `notificationDeliveries` | `NotificationDelivery` / `notification_deliveries` | Maps provider status/message ID, outcome, error, notification type, attempt/sent timestamps. | Source notification/outbox and device must resolve; unresolved required references fail the record. | MIGRATED |
| `audit_logs` | `AuditLog` / `audit_logs` | Retains source payload in `details`, source collection/document identity, action, timestamps, and stable target entity ID when resolvable. Firestore snapshot `update_time` supplies missing audit `updatedAt`. | Actor/entity/campus FKs map when possible; unresolved IDs remain in `details`, target FKs are null, and reconciliation reports the orphan. | MIGRATED |
| `campus_assignment_audit` | `AuditLog` / `audit_logs` | Preserves assignment history as source-identified audit rows, including previous/new campus IDs in `details`; does not create historical `CampusAssignment` rows. | Target user, actor, and campus FKs map when possible; previous/new campus references are checked. | MIGRATED |
| `queue_audit_logs` | `AuditLog` / `audit_logs` | Preserves source payload and source identity. | Queue reference and actor map when possible; unresolved IDs remain in `details` and are reported. | MIGRATED |
| `lost_found_audit_logs` | `AuditLog` / `audit_logs` | Preserves source payload and source identity. | Report/claim, actor, and campus references are checked; unresolved IDs remain in details and are reported. | MIGRATED |
| `event_audit_logs` | `AuditLog` / `audit_logs` | Preserves source payload and source identity. | Event, actor, and campus references are checked; unresolved IDs remain in details and are reported. | MIGRATED |
| `announcement_audit_logs` | `AuditLog` / `audit_logs` | Preserves source payload and source identity. | Announcement, actor, and campus references are checked; unresolved IDs remain in details and are reported. | MIGRATED |
| `campus_codes` | Canonical `Campus.code`; no separate table | Derived lookup document ID is checked against canonical campus code. | `campus_id` must map to the same campus as the code. | DERIVED |
| `queue_active_entries` | Canonical `QueueEntry`; no separate table | Deterministic SHA-256 source key and active status are checked against queue entry rows. | Queue, user, entry pointer, and status must agree. Active source entries are compared to active target entries. | DERIVED |

#### Cross-cutting conversion and deletion rules

- Datetimes with offsets normalize to UTC. Naive source datetimes are interpreted as UTC. Missing timestamps use an explicitly implemented entity fallback or produce a redacted per-record failure; they are not guessed from local machine time.
- Missing optional scalars generally map to `NULL` or a model default. Invalid required values, enums, booleans, integers, malformed nested objects, and missing required references are recorded as failed migration rows with redacted error codes.
- Source status values are uppercased and validated; `CANCELED` event-registration status is accepted as `CANCELLED`. Unknown values are not silently coerced.
- Alias collisions and duplicate business keys (email, campus code, queue token/active user, and model-specific unique pairs) are reported rather than silently selected.
- The importer has no general `deletedAt`/`isDeleted` mapping and does not delete target rows when a source document disappears. Recognized archived/cancelled/resolved statuses are retained; deleted/missing source documents and target-only rows require reconciliation review.
- Fields not consumed by a domain mapper are not automatically copied. Audit payloads are the exception. Signed image URL query/fragment data and source outbox claim tokens are intentionally omitted. A complete source export is required to identify other unsupported fields.
- The target UUID is not the Firebase document ID. The migration ledger maps source collection/document identity to the target key; references are translated through that ledger. Audit rows additionally retain source identity directly in `audit_logs.source_collection` and `source_document_id`.

#### Confirmed findings and disposition

1. **Fixed and regression-tested profile omission:** legacy profile writes use `photoURL`; the importer now accepts `photoURL` as well as `photoUrl`/`photo_url`.
2. **Fixed and regression-tested outbox eligibility:** the PostgreSQL worker does not claim `PROCESSING` rows. Import now requeues them as unclaimed `PENDING`, preserves attempts/fence/retry scheduling, and records the transformation in the ledger. This is at-least-once delivery: stop/drain legacy workers at cutover and account for possible duplicate pushes from in-flight sends.
3. **Actual source inventory/parity remains blocked:** emulator inventory still enumerates declared importer names, while the new offline JSONL adapter inventories every collection included in a supplied snapshot and reports unknown names. It does not discover collections omitted from that snapshot, read native Firestore exports, or independently prove manifest completeness. No authorized source inventory/export was supplied for this audit.
4. **Known non-lossless transformations:** signed image URL query/fragment components and ephemeral Firestore outbox claim tokens are deliberately not copied. Firebase Auth password hashes are not in Firestore profile documents and cannot be migrated by this importer; affected users require the separate verified recovery flow.
5. **Assignment representation:** current membership is imported to `User.campus_id`; legacy assignment history is retained in `AuditLog.details`, not materialized as `CampusAssignment` history rows. Confirm this meets target business requirements before cutover.

Known transformations and limitations:

- Queue waiting/serving counts are rebuilt from migrated entries; the next token is kept above both the source counter and imported token maximum. Counter reconciliation reports source/target discrepancies.
- Embedded Lost & Found image metadata is represented in PostgreSQL. Query strings and fragments are stripped from source image URLs so signed URL credentials are not copied.
- Plaintext device tokens are encrypted before persistence. A valid `FCM_DEVICE_TOKEN_ENCRYPTION_KEY` is required. Token values are excluded from reconciliation details and error reports.
- Outbox claim tokens and active leases are not copied. A `PROCESSING` record becomes unclaimed `PENDING`, with attempts, fence, and retry time retained and the transformation recorded. This intentionally enables PostgreSQL delivery and is at-least-once.
- The importer can map Lost & Found matches and notification delivery records if present, but the normal Firebase app path does not currently persist Lost & Found match records.
- Firestore audit source payloads are retained in `AuditLog.details`; source timestamps, including snapshot update time when a document has no `updatedAt`, are retained. The migration stores unresolved actor/entity/campus references as null FKs while preserving original IDs in details; reconciliation reports unresolved relationships rather than silently treating them as matched.
- `campus_codes` and `queue_active_entries` are not copied into redundant PostgreSQL tables. Their lookup/invariant behavior is represented by canonical campus and queue-entry rows and is checked through derived-collection reconciliation.

Consequently, a clean local fixture reconciliation does not establish parity for a real Firestore project, unenumerated source collections, absent application-generated data, or any source field not represented above.

### Collection inventory and classifications

These are the collection names explicitly declared by the importer and dry-run inventory. CamelCase aliases are kept separate where the Firebase source can contain both spellings. `MIGRATED` means there is an importer mapping into PostgreSQL; it does not mean a live-project parity check has been performed. `DERIVED` means the source is checked against canonical or embedded source data without creating a duplicate source table.

| Firestore collection / inventory name | Classification | Destination or rationale |
|---|---|---|
| `campuses` | MIGRATED | `campuses` |
| `users` | MIGRATED | `users`, retaining Firebase UID mapping |
| `queues` | MIGRATED | `queues` |
| `queue_counters`, `queueCounters` | MIGRATED | `queue_counters`, rebuilt/reconciled from entries |
| `queue_entries`, `queueEntries` | MIGRATED | `queue_entries` |
| `lost_found_reports`, `lostFoundReports` | MIGRATED | `lost_found_reports` |
| `lost_found_claims`, `lostFoundClaims` | MIGRATED | `lost_found_claims` |
| `lost_found_matches`, `lostFoundMatches` | MIGRATED | `lost_found_matches` when source documents exist; the Firebase app path currently computes matches without persisting them |
| `announcements` | MIGRATED | `announcements` |
| `events` | MIGRATED | `events` |
| `eventRegistrations` | MIGRATED | `event_registrations`, from nested event registration subcollections |
| `notifications` | MIGRATED | `notifications`, including read state and read timestamp |
| `notification_preferences`, `notificationPreferences` | MIGRATED | `notification_preferences` |
| `user_devices`, `notificationDevices` | MIGRATED | `user_devices`, with encrypted token storage |
| `notification_outbox`, `notificationOutbox` | MIGRATED | `notification_outbox` |
| `notification_deliveries`, `notificationDeliveries` | MIGRATED | `notification_deliveries` |
| `audit_logs` | MIGRATED | `audit_logs`, with stable source identity |
| `campus_assignment_audit` | MIGRATED | `audit_logs`; previous/new campus IDs remain in source details and are reconciled |
| `queue_audit_logs` | MIGRATED | `audit_logs`, with queue relationship reconciliation |
| `lost_found_audit_logs` | MIGRATED | `audit_logs`, with report/claim relationship reconciliation |
| `event_audit_logs` | MIGRATED | `audit_logs`, with event relationship reconciliation |
| `announcement_audit_logs` | MIGRATED | `audit_logs`, with announcement relationship reconciliation |
| `lostFoundImages` | DERIVED | Synthetic inventory generated from embedded Lost & Found `images`; mapped as image metadata, not an independent Firestore collection |
| `campus_codes` | DERIVED | `code` document ID and `campus_id` are checked against the mapped `Campus.code` and campus identity; no redundant table |
| `queue_active_entries` | DERIVED | Hash key, entry pointer, queue/user relationship, and status are checked against `queue_entries`; active index state is compared with PostgreSQL active entries; no redundant table |

No collection in the declared inventory is classified `INTENTIONALLY_EXCLUDED`, `OBSOLETE`, or `BLOCKED` based on current source-code evidence. This inventory cannot prove that a deployed Firebase project has no additional collections; a complete emulator/project inventory and owner confirmation are still required before cutover.

### Source-code evidence

- [`campuses/service.py`](../backend/app/modules/campuses/service.py) creates and updates `campus_codes/{code}` transactionally with campus records, checks the lookup during code changes, and removes stale lookup entries. PostgreSQL's unique `Campus.code` is the canonical representation.
- [`queues/entry_service.py`](../backend/app/modules/queues/entry_service.py) uses the SHA-256 of `queue_id:student_uid` as the active-index document ID, sets it when a queue entry is joined, and updates its status with entry transitions. PostgreSQL's partial unique active-entry index represents the active uniqueness rule.
- [`auth/service.py`](../backend/app/modules/auth/service.py), [`campuses/service.py`](../backend/app/modules/campuses/service.py), [`queues/reconciliation_service.py`](../backend/app/modules/queues/reconciliation_service.py), [`lost_found/service.py`](../backend/app/modules/lost_found/service.py), [`lost_found/image_service.py`](../backend/app/modules/lost_found/image_service.py), [`events/service.py`](../backend/app/modules/events/service.py), and [`announcements/service.py`](../backend/app/modules/announcements/service.py) append the six listed audit collections at their respective user, campus, queue, lost-found, event, and announcement mutations. The migration retains the source identity and original audit payload in `AuditLog`.
- [`lost_found/matching_service.py`](../backend/app/modules/lost_found/matching_service.py) computes match results for the Firebase route; that route returns results without persisting a Firestore match collection. The PostgreSQL route in [`postgres_features.py`](../backend/app/api/v1/postgres_features.py) does persist `LostFoundMatch` rows. The migration accepts legacy Firestore match rows if they exist but does not infer that the Firebase application emitted them.

### Derived collection reconciliation and limitations

- For `campus_codes`, reconciliation checks each source document ID against a PostgreSQL campus code and verifies its `campus_id` mapping. A missing or unrelated target campus is reported as missing, unexpected, or a reference mismatch.
- For `queue_active_entries`, reconciliation validates the deterministic SHA-256 document key, referenced source and target entry, queue/user identity, and status. It also compares active (`WAITING`/`SERVING`) source index records with PostgreSQL active queue entries. Terminal source index records are checked for a valid current entry pointer but are not counted as active matches.
- Both derived reports include source/target counts, matches, missing/unexpected targets, duplicates, reference mismatches, malformed records, and hashed record identifiers. The CLI returns non-zero for reconciliation mismatches.
- Reconciliation target counts include all PostgreSQL rows. Unrelated or pre-existing rows are therefore reported as unexpected; use a fresh disposable target or independently account for them.

- The legacy importer and `--reconcile` CLI read a loopback Firestore emulator. `--reconcile-export` consumes only the documented JSONL snapshot format and inventories all collections present in that file, including unknown names.
- Offline comparison reports field paths and mismatch categories for mapped attributes, references, timestamps, required fields, and unsupported fields. Values are redacted by default; IDs are hashed. A checksum drift without an explanatory field-level match remains a manual-review item.
- Source relationship fields that do not have their own PostgreSQL column are still reconciled: queue-entry `campusId` is checked against its queue, nested event-registration `campusId` against its event, notification-outbox `userId` against its notification owner, and delivery `userId` against its device owner. These checks report unresolved or mismatched references instead of classifying the fields as unsupported.
- Before cutover, pause/drain old outbox workers, review outstanding deliveries and retry scheduling, and approve the at-least-once duplicate-delivery risk. Never copy a source claim token to PostgreSQL.
- Lost & Found image URL query/fragment components are intentionally discarded because they may contain signed credentials. If those values are business data rather than temporary URL credentials, move the durable provider identifier/metadata into explicit fields; never persist signed secrets to preserve byte-for-byte URLs.

## Disposable execution

Set `TEST_DATABASE_URL` and `DATABASE_URL` to the same loopback disposable PostgreSQL database using a secure local environment mechanism. Do not place database passwords in this runbook or shell history. The URL values are intentionally not included below.

```powershell
$env:APP_ENV="testing"
$env:USE_FIREBASE_EMULATORS="true"
$env:FIRESTORE_EMULATOR_HOST="127.0.0.1:8080"
$env:TEST_DATABASE_URL=$env:DATABASE_URL
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
alembic upgrade head
$env:FIRESTORE_POSTGRES_MIGRATION_CONFIRMED="1"
python scripts/migrate_firestore_to_postgres.py --execute
```

Execution is per-document and idempotent through the migration ledger. Each record is isolated with a PostgreSQL savepoint; a failed record is rolled back, assigned a redacted error code, and can be retried after correcting the source. Successful records are committed independently, so interruption does not roll back prior successful records. This does not make the entire migration atomic.

## Record-level reconciliation

After execution, run the read-only comparison:

```powershell
python scripts/migrate_firestore_to_postgres.py --reconcile |
    Out-File -Encoding utf8 migration-reconciliation.json
```

The emulator-backed machine-readable report provides, per migrated entity and derived collection: source and target counts, matched records, missing and unexpected targets, duplicate records, relationship/reference mismatches, timestamp/read-state mismatches, checksum drift, and records that could not be migrated. Record identifiers in mismatch details are hashed; device tokens, credentials, and source personal data are not included.

Use `--reconcile-export` for the offline JSONL workflow described above. The adapter inventories the supplied file, not the original Firestore project; do not treat it as proof that no omitted collections exist.

Target counts include all rows in the selected PostgreSQL tables. Interpret `unexpected_target_records` as migration-created drift only on an empty disposable database or when unrelated pre-existing target rows have been independently accounted for. A count match alone is not proof of parity. Review every mismatch, all declared collections, and any additional deployed-project collections before any cutover.

## Fake-source / disposable-PostgreSQL test

The test uses synthetic Firestore documents and a local PostgreSQL database; it never contacts Firebase. Use a fresh disposable database at Alembic head so rows from prior runs cannot affect uniqueness or unexpected-target counts. Supply `TEST_DATABASE_URL` and `DATABASE_URL` through a secure local environment mechanism; their values are intentionally omitted:

```powershell
$env:APP_ENV="testing"
$env:RUN_POSTGRES_MODEL_TESTS="1"
$env:TEST_DATABASE_URL=$env:DATABASE_URL
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
alembic upgrade head
python -m pytest -q tests/test_migration_service.py tests/test_migration_execution_guard.py
```

This local fixture evidence is not migration parity evidence for any real Firestore project.

## Phase 3 reconciliation verdict

**PARTIALLY VERIFIED** — synthetic migration and reconciliation fixtures pass on disposable PostgreSQL 16.16. The latest fixture covers 32 source records across 23 populated importer inventory entities, four application roles, two campuses, current campus assignments and assignment history, domain records, delivery state, malformed/duplicate/broken-reference cases, and timezone-aware timestamps.

Latest Phase 3C verification: the focused offline-export and migration-guard tests passed **26 tests**; the migration-service suite passed **6 tests**, including its gated integration, against a separate fresh PostgreSQL 16.16 database. The full backend suite passed **892 tests**, with **39 skipped** and **11 warnings**, with Auth-v2 and PostgreSQL connection gates enabled. Fresh disposable PostgreSQL 16.16 databases upgraded through `20261228_0008`; `alembic check` reported no new operations. The integration test ran in isolation from the full suite to avoid unrelated synthetic rows affecting unexpected-target counts. This remains synthetic verification only.

**Actual authorized source-export reconciliation: BLOCKED.** No authorized Firestore inventory or export was supplied. The offline adapter accepts only the versioned JSONL representation and inventories collections in that supplied file; it does not read native Firestore exports or discover collections omitted from the export. Synthetic data does not establish parity for the deployed project.

Phase 3C validation was exercised locally with synthetic inputs. Validation requires a single `.jsonl` file, checks its SHA-256 before/after parsing, verifies UTF-8/JSONL structure, manifest counts, nested parent identities, duplicate identities/aliases, timestamp fields, and supported JSON values, then emits a redacted inventory report. Missing known inventory entries and unknown collections block target reconciliation. The validator cannot establish export provenance or sanitization. No validation or reconciliation report for a real Firestore export exists.

**Remaining manual review:** obtain and inventory an authorized non-production source export; convert it to the supported JSONL format; confirm that all real collections and fields are represented; approve the retained audit-only assignment history, intentional signed-URL claim removal, and at-least-once outbox requeue; resolve account password re-enrollment; review all field-level and record-level differences. Do not cut over until those actions and owner sign-off are complete.

## Production parity checklist

Before proposing a cutover:

1. Approve an isolated, non-production source and target and confirm project/database identity independently.
2. Obtain and review a complete source-project collection inventory, confirm it matches the declared inventory/classifications above, and resolve any additional collections or source fields not represented by the importer.
3. Run dry-run inventory, then an explicitly approved non-production execution.
4. Run reconciliation from an empty target and review every redacted record mismatch, duplicate, orphan, and failed record.
5. Demonstrate interrupted-run recovery, corrected-record retry, rerun idempotency, and referential integrity on representative synthetic records.
6. Reconcile source UID-to-user mappings, campus ownership and code indexes, queue ordering/counters/active indexes, all audit history and references, Lost & Found claims/images/matches, event registrations/capacity, notification read state, preferences/devices/outbox, and all relevant timestamps.
7. Obtain application-owner sign-off for unsupported or intentionally transformed fields, verify backup/restore and rollback procedures, and independently review the parity report.
8. Perform any future production migration only under a separately approved plan and production-specific change controls. This runbook and local tests do not authorize one.

## Rollback

The importer does not delete Firestore source documents. It writes or reconciles PostgreSQL records and must target only the disposable local database described above. For local fixture cleanup, discard only the named disposable environment through its normal owner-approved lifecycle.

Before any future migration, take and verify a PostgreSQL backup and retain the Firestore source unchanged. If validation fails before traffic cutover, stop the importer and continue using the existing source of truth; do not attempt destructive SQL or Alembic downgrade. After target writes or traffic cutover, recovery requires an approved application/data reconciliation plan and restoring a verified backup to a separate recovery database before any controlled switch. A database restore cannot reverse external notifications or other side effects already emitted.
