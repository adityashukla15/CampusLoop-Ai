# Notification delivery

## Architecture

PostgreSQL is the source of truth for notification content, read state,
preferences, device subscriptions, and delivery attempts. In-app history works
without any push provider. Every notification may have an outbox row; a
separately runnable worker attempts push delivery through provider adapters.

The active API is authenticated with Auth-v2. Device ownership is taken from
the authenticated PostgreSQL user, never from a caller-supplied user ID.
Relevant routes are:

- `GET /api/v1/auth-v2/notifications/push-status`
- `POST /api/v1/auth-v2/notifications/devices`
- `GET /api/v1/auth-v2/notifications/devices`
- `DELETE /api/v1/auth-v2/notifications/devices/{device_id}`
- `GET` and `PATCH /api/v1/auth-v2/notifications/preferences`

`push-status` distinguishes providers that are disabled from Web Push
registration that still needs configuration. It reports no keys or
subscription details. The API can confirm its public registration settings;
the worker's private VAPID configuration must be checked independently.

## Providers

### Standard browser Web Push

The browser uses the standard Notifications, Service Worker, and Push APIs;
the Firebase Web SDK is not part of this flow. The UI requests permission only
after a user action, registers `service-worker.js`, creates or reuses a
`PushSubscription`, and sends its endpoint and encryption keys through the
authenticated API. The API validates the HTTPS endpoint against supported
push-service domains and encrypts the complete subscription before storing it.
Endpoints and keys are never returned by device-list APIs or written to logs.

The worker's Web Push adapter uses VAPID. Configure:

| Variable | Where | Purpose |
|---|---|---|
| `WEB_PUSH_ENABLED` | API and worker | Explicit provider opt-in; defaults to `false`. |
| `WEB_PUSH_PUBLIC_KEY` | Frontend build, API, and worker | Public VAPID key used when subscribing and sending. |
| `WEB_PUSH_PRIVATE_KEY` | Worker secret store only | Private VAPID signing key. Never expose it to browser builds or logs. |
| `WEB_PUSH_SUBJECT` | Worker | VAPID contact URI, such as a `mailto:` address. |
| `WEB_PUSH_TIMEOUT_SECONDS` | Worker | Provider request timeout; defaults to 10 seconds and is bounded to 1–60 seconds. |
| `DEVICE_SUBSCRIPTION_ENCRYPTION_KEY` | API and worker | Shared symmetric key for encrypted FCM tokens and Web Push subscriptions. |
| `VITE_WEB_PUSH_PUBLIC_KEY` | Frontend build | Public VAPID key; safe to include in browser assets. |

Generate a unique VAPID key pair for each deployment using a trusted Web Push
tool. Store the private key in the worker's secret manager. Set the public key
to the same value in the API and frontend build configuration. Do not copy
sample signing values between environments.

For compatibility with already stored FCM tokens, the encryption helper falls
back to `FCM_DEVICE_TOKEN_ENCRYPTION_KEY` when the generic encryption setting
is absent. During transition, the generic value must be exactly the existing
key. Changing that key without decrypting and re-encrypting stored rows makes
their subscriptions unreadable; key rotation requires a separately planned
data migration.

The API accepts Web Push endpoints only on the configured provider host
families. It rejects arbitrary hosts, non-HTTPS URLs, credentials in URLs,
nonstandard ports, and fragments to reduce server-side request forgery risk.
New push providers must be added to this validation policy before rollout.

### Optional FCM adapter

`FCM_ENABLED=false` by default. Existing native/legacy FCM tokens remain
supported by a separate adapter. Firebase Admin is installed only through
`requirements-firebase.txt`; the standard API and worker images use
`requirements.txt`. To build an FCM-enabled worker image, explicitly install
the optional requirements and supply the project's authorized credentials.
Do not enable legacy Firebase compatibility routes in production.

## Preferences and subscriptions

The preference API stores the global `push_enabled` setting and per-notification
type choices in PostgreSQL. These preferences can be changed even when no
provider is currently available; push delivery remains unavailable until a
provider is configured. In-app notification history is unaffected.

Web subscriptions are associated with their authenticated owner. Updating a
subscription by device ID is allowed only for that owner. The UI also supports
removing the server-side device record and unsubscribing the current browser.
Expired 404/410 provider responses deactivate the affected subscription; users
can register again after browser permission or subscription renewal.

Logging out does not currently delete the server-side subscription or
unsubscribe the browser. The device remains owned by the account that
registered it; registering the same endpoint while signed in as another
account is rejected rather than transferring ownership. On a shared browser,
remove the device from Notification settings before signing out if it should
stop receiving that account's notifications.

## Worker operation and delivery semantics

Run the PostgreSQL-only worker with:

```powershell
Set-Location backend
$env:APP_COMPONENT = "notification-worker"
python -m app.workers.notification_outbox_worker
```

The worker handles SIGINT/SIGTERM for graceful shutdown. With no configured
provider it logs an explicit idle status and does not poll the database.
Provider errors use stable codes; logs contain aggregate batch counts and error
types, not notification bodies, endpoints, tokens, or subscription keys.

Eligible PostgreSQL rows are claimed in a transaction using
`FOR UPDATE SKIP LOCKED`; concurrent workers therefore do not process the same
row simultaneously. The row lock is held during the provider request and the
final state is committed in the same transaction. If a process or database
connection fails, PostgreSQL releases the lock and rolls back the claim.
Provider delivery and database commit are not atomic: a provider may accept a
push immediately before a database failure, so a retry can send a duplicate.
The system provides at-least-once processing, not exactly-once delivery.

Transient provider failures use bounded exponential backoff. After the
configured maximum attempts, the outbox row becomes `FAILED` and remains
available for operational review; no automatic deletion or cutover occurs.
Invalid/expired subscriptions are deactivated. The worker's `SENT` state means
the provider accepted the request, not that a device received or displayed it.
Provider requests have a bounded timeout so a stalled delivery does not hold a
PostgreSQL row lock indefinitely.

PostgreSQL claim and delivery updates are committed together. Before each
batch, stale `PROCESSING` rows older than
`NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS` are reset to `PENDING` and cleared
of claim metadata. If the worker process or DB connection fails, the current
transaction rolls back and the row remains eligible for retry. This prevents
abandoned claims indefinitely occupying a row, but it does not eliminate
at-least-once duplicate delivery risk.
`fence_token` is incremented for each claim/recovery but is not a
compare-and-set fencing mechanism; `FOR UPDATE SKIP LOCKED` is the current
concurrency guard.

## Deployment configuration

The checked-in `render.yaml` defines separate API and worker services. Both
default Web Push and FCM off. The API needs the public VAPID key and
subscription-encryption key; the worker needs the database URL, the same
encryption key, public key, private VAPID key, and subject. Configure these
values in the hosting platform's secret/settings interface. The manifest is
not proof that dashboard secrets have been set or that a deployment is live.

The checked-in worker build installs core requirements only. For optional FCM,
the worker image must additionally install `requirements-firebase.txt`.
Compose exposes the worker through its `worker` profile and defaults its
Firebase Admin build argument to false. Never place private VAPID values or
service-account credentials in frontend build arguments.

There is no worker heartbeat endpoint. Use the platform's process status and
sanitized worker logs to verify it is polling. API push status only describes
API-side provider/registration settings and does not assert live delivery.

## Local browser and provider verification

The frontend requires a secure context for Service Workers and Push API
registration. `http://localhost` and loopback origins are secure contexts in
supported browsers; deployed sites require HTTPS. The service worker is served
from the application root as `service-worker.js`.

For an end-to-end test, use a fresh disposable PostgreSQL 16 database bound
only to loopback, set `APP_ENV=testing`, and explicitly set `TEST_DATABASE_URL`
to that database while leaving `DATABASE_URL` empty. Run Alembic migrations,
seed only synthetic Auth-v2 accounts, and generate a new VAPID key pair for
the test. Set the public key for the API and frontend, and keep the private key
only in the worker's temporary test environment. Never source test settings
from a production `.env`.

With the API and worker pointed at that same disposable database, run the
Playwright `web-push.e2e.js` test in Chromium using
`CAMPUS_E2E_WEB_PUSH=1` and the synthetic student, faculty, and admin
credentials. This test uses real browser permission, service worker, and
PushManager APIs and sends a synthetic notification through the configured
push service; the external push service may still be unavailable in a
restricted network. The click handler is exercised in the service-worker
context; this does not automate a physical operating-system notification click.
Unit tests with mocked `PushManager` or providers are not evidence of live
provider delivery.

Troubleshooting:

- `WEB_PUSH_NOT_CONFIGURED` means API registration is disabled or lacks its
  public key.
- A worker with incomplete private-key or subject settings logs a clear idle
  status; API push status alone cannot report worker readiness.
- 404/410 provider responses deactivate an expired subscription. Other
  permanent 4xx responses fail that device attempt; timeout, throttling, and
  provider 5xx responses are retried with bounded backoff.
- If a subscription already exists for a different account, remove it while
  signed in as its current owner; the API does not silently reassign it.

## Firebase dependency inventory

| Dependency/use | Classification | Notes |
|---|---|---|
| `pywebpush` | Active notification dependency | Standard Web Push adapter; no Firebase credentials. |
| `firebase-admin` in `requirements-firebase.txt` | Optional | Required only when building/enabling FCM or running gated legacy Firebase paths. |
| Firebase Admin initialization, Auth verification, Firestore routes and database helpers | Compatibility-only | Kept for explicitly gated legacy functionality; not part of Auth-v2/PostgreSQL notifications. |
| Firestore-to-PostgreSQL importer and export/reconciliation tools | Migration-only | Retained; not removed as part of push migration. |
| Firebase Auth/Firestore emulator integration tests | Test-only | Opt-in and must use the dedicated local emulator project. |
| Firebase Web SDK packages and browser messaging worker | Removed | Browser registration now uses standard Web Push APIs. |

## Verification limits

Adapter and worker tests use synthetic subscriptions and mocked provider
responses. They can verify validation, encryption, retry behavior, expiration
handling, and database state, but they do not prove a real browser subscription
or external push delivery. Live provider testing requires a separately
authorized test browser and provider configuration. No production service
access or deployment is implied by local tests.
