# Backend Deployment Readiness

This document describes configuration and operational requirements; it does
not claim that the application or any external provider has been deployed.
The core API uses PostgreSQL and Auth-v2. Standard Web Push uses a
provider-independent VAPID adapter; FCM remains an optional adapter.

## Runtime and startup

- Supported runtime: Python 3.12.
- Install dependencies from `backend/requirements.txt`.
- Application entry point: `app.main:app`.

From the backend directory, start the ASGI server with:

```powershell
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Configure the hosting platform's port and process supervision according to
that platform. A small optional Docker Compose setup is provided for local
development; it is not a hosting-provider manifest and does not deploy the
application.

## Optional local Docker setup

The root `compose.yaml` builds the API and frontend, publishing them only on
`127.0.0.1`. The API image runs as a non-root user, has a liveness healthcheck,
and excludes local environment files, credentials, tests, and artifacts from
its build context. The frontend is built with Node and served by unprivileged
Nginx; it uses SPA fallback routing and proxies `/api/v1` to the API service.
A named volume preserves local ML artifacts. The notification worker is
opt-in and does not run with the default API service.

From the repository root in PowerShell:

```powershell
if (-not (Test-Path backend\.env)) {
    Copy-Item backend\.env.example backend\.env
}
```

Edit `backend\.env` locally with PostgreSQL, unique Auth-v2 signing secrets,
SMTP, and any optional ImageKit settings needed for local development. Web
Push and FCM default to disabled; Firebase credentials are not required for
the API, frontend, authentication, PostgreSQL operations, or in-app
notifications.

```powershell
docker compose up --build -d postgres api frontend
Invoke-WebRequest http://127.0.0.1:8000/api/v1/ready
```

For the frontend, create its local build-time settings file if needed:

```powershell
if (-not (Test-Path frontend\.env)) {
    Copy-Item frontend\.env.example frontend\.env
}
```

Set the optional `VITE_WEB_PUSH_PUBLIC_KEY` only when browser push is enabled.
This public VAPID value is a frontend build-time setting; never put a VAPID
private key, Firebase Admin, or ImageKit private credentials there. The
Compose frontend uses `/api/v1` as its API base and Nginx forwards those
requests to the API.

Build and run the local API and frontend together with:

```powershell
docker compose --env-file frontend/.env up --build -d frontend
```

Open `http://127.0.0.1:5173` by default. Change the local port with
`FRONTEND_PORT` in the Compose interpolation environment. The frontend waits
for the API healthcheck. Rebuild the frontend after changing its optional
`VITE_WEB_PUSH_PUBLIC_KEY`. Do not pass backend secrets as build arguments.

The notification worker is separate and opt-in. With both providers disabled,
it remains idle without polling PostgreSQL. To enable Web Push, set
`WEB_PUSH_ENABLED=true` and `WEB_PUSH_PUBLIC_KEY` on the API and worker, and
provide the same `DEVICE_SUBSCRIPTION_ENCRYPTION_KEY` to both. The worker also
needs `WEB_PUSH_PRIVATE_KEY` and `WEB_PUSH_SUBJECT`; keep the private key in
the worker's protected environment. The frontend needs the matching public
key. Then start:

```powershell
$env:WEB_PUSH_ENABLED = "true"
docker compose --profile worker up --build -d api notification-worker
docker compose logs -f api notification-worker
```

The standard API image installs `requirements.txt` and does not install
Firebase Admin. The standard worker uses the same core requirements. FCM is
optional; only when enabling that adapter, set `FCM_ENABLED=true` and rebuild
the worker with `INSTALL_FIREBASE_ADMIN=true` to install
`requirements-firebase.txt`.
Stop local containers with `docker compose down`; this preserves the named
volumes. Do not use `--volumes` if local PostgreSQL or model artifacts should
remain.

## Production environment

Set these values in the hosting platform's protected runtime configuration:

| Variable | Production requirement |
| --- | --- |
| `APP_ENV` | `production` |
| `DATABASE_URL` | PostgreSQL connection URL |
| `AUTH_V2_ENABLED` | `true` |
| `AUTH_V2_ACCESS_TOKEN_SECRET`, `AUTH_V2_REFRESH_TOKEN_SECRET`, `AUTH_V2_PASSWORD_RESET_SECRET` | Three distinct high-entropy secrets |
| `FRONTEND_URL`, `CORS_ORIGINS` | Deployed HTTPS frontend and exact HTTPS origins |
| `AUTH_V2_COOKIE_SECURE`, `AUTH_V2_COOKIE_SAMESITE` | `true` and `none` for the separate Vercel/Render origins |
| `SMTP_HOST`, `SMTP_FROM_EMAIL`, TLS settings | Password-reset email delivery |
| `DEBUG` | Omit or set to `false`; production rejects `true` |
| `WEB_PUSH_ENABLED`, `WEB_PUSH_PUBLIC_KEY` | Optional browser registration configuration |
| `DEVICE_SUBSCRIPTION_ENCRYPTION_KEY` | Shared API/worker encryption key when storing push subscriptions |
| `FCM_ENABLED` | Optional FCM adapter; defaults to `false` |

Example shape only; replace the values with approved settings:

```dotenv
APP_ENV=production
DATABASE_URL=<managed-postgresql-url>
CORS_ORIGINS=["https://frontend.example.com"]
AUTH_V2_COOKIE_SECURE=true
AUTH_V2_COOKIE_SAMESITE=none
DEBUG=false
WEB_PUSH_ENABLED=false
FCM_ENABLED=false
```

`SameSite=None` requires `Secure`. The Vercel frontend proxies `/api/v1/*`
requests to the Render API so refresh and CSRF cookies remain first-party;
direct browser requests between the separate Vercel and Render sites can still
be blocked by third-party-cookie restrictions.

Do not commit real deployment values to `.env`, workflow files, or source
control. Firebase credentials are not required by the API, frontend, or
standard Web Push worker.

The checked-in Render manifest defines separate API and worker services; both
providers default off. The API uses `requirements.txt`; the standard worker
also uses `requirements.txt` and does not require Firebase. To enable Web Push,
configure the API public VAPID key and shared subscription-encryption key, then
configure the worker's `DATABASE_URL`, the same encryption key, matching
public key, VAPID private key, and subject in protected service settings. This
repository manifest does not prove that Render dashboard secrets are set or
that a live deployment exists. To use optional FCM instead, explicitly change
the worker build to install `requirements-firebase.txt` and configure its
authorized Firebase credentials.

For Vercel, set `VITE_API_BASE_URL=/api/v1`; `frontend/vercel.json` proxies
that path to the Render API. Verify the rewrite after deployment. Only when
enabling browser push, set the public
`VITE_WEB_PUSH_PUBLIC_KEY` and rebuild the frontend. Never set private VAPID
keys, Admin credentials, or encryption keys in frontend build variables.

`LOG_LEVEL` is optional and defaults to `INFO`; production logs use structured
JSON. Notification retry controls (`NOTIFICATION_OUTBOX_MAX_ATTEMPTS`,
`NOTIFICATION_OUTBOX_BATCH_SIZE`,
`NOTIFICATION_OUTBOX_BASE_BACKOFF_SECONDS`,
`NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS`, and
`NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS`) have validated defaults and can be
overridden when needed. The dedicated notification worker also uses
`NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS` (default 5 seconds).

## Bounded lists and queue counter reconciliation

Audited list endpoints support bounded `limit` values and optional
`start_after` document-ID cursors. Use the last returned item's document ID as
the next request's cursor. Existing array/wrapper response shapes are
unchanged. Cursors outside the active query scope are rejected with HTTP 400.
See the API OpenAPI schema for each route's specific maximum page size.

An active administrator can inspect one queue's counters with
`POST /api/v1/queues/{queue_id}/reconcile-counters`. Omit `apply` or send
`{"apply": false}` to get a dry-run report. Only send `{"apply": true}` after
reviewing the report to request a repair. The operation examines at most 5,000
queue entries, refuses repair when that scan is incomplete, guards against a
concurrent counter update transactionally, and records successful repairs in
`queue_audit_logs`. If the operation reports a conflict, rerun the dry run.
This is an operational maintenance endpoint, not an automatic scheduler.

## Monitoring and observability

The API generates an opaque `X-Request-ID` for each HTTP request and includes
it in application logs and the response header. Client-supplied request IDs
are not trusted. Structured logs redact sensitive values and do not include
request bodies, authorization headers, user identifiers, or device tokens.

`GET /api/v1/metrics` returns aggregate, process-local JSON counters for HTTP
requests by method/status, request latency totals/maxima, dependency readiness,
and ML-versus-fallback prediction counts. It does
not include request paths, identities, or credential data. The endpoint is
unauthenticated and is intended for local/demo monitoring; restrict access at
the network boundary before exposing it beyond a trusted environment. Metrics
reset on process restart and are not shared across API instances.

`GET /api/v1/ready` checks PostgreSQL in production or when
`POSTGRES_READY_CHECK_ENABLED=true`. `/api/v1/health` remains a lightweight
liveness check. The dedicated notification worker emits structured batch outcome and
duration metrics to its own logs; those are not visible through the API
process's metrics endpoint. Queue prediction records aggregate model and
fallback counts. No external monitoring service, metrics database, or paid
infrastructure is configured by this implementation.

Approved queue ML models are stored as versioned `.joblib` files under
`ML_ARTIFACTS_DIR`. The default is `backend/.artifacts`; set
`ML_ARTIFACTS_DIR` to another writable local path when needed. Relative paths
are resolved from the backend process working directory. Keep this directory
on persistent local storage if artifacts must survive restarts. This is a
single-filesystem backend, not shared storage for multiple instances, and it
does not upload artifacts to a cloud service. Model versions are retained
without automatic pruning.

The registry verifies each artifact's SHA-256 checksum before deserialization
and falls back to baseline predictions if the selected artifact is missing or
invalid. A checksum detects accidental corruption but does not establish trust:
only load files from a directory writable by the trusted backend process.

## API rate limiting

The API uses a small, thread-safe in-memory sliding-window limiter. It needs no
database, Redis, paid service, or external infrastructure. Authenticated write
routes use the authenticated PostgreSQL user; sensitive authentication
requests use the socket peer IP so unauthenticated attempts are also counted.
Arbitrary `X-Forwarded-For` and `Forwarded` headers are ignored. If a trusted
reverse proxy is added later, configure trust at the server/proxy boundary
rather than accepting client-supplied forwarding headers.

Defaults are configured in `.env.example`:

| Policy | Default limit | Applies to |
| --- | --- | --- |
| `RATE_LIMIT_AUTH_*` | 10 requests / 60 seconds | Auth-v2 registration, login, refresh, and password-reset endpoints, per socket IP |
| `RATE_LIMIT_QUEUE_WRITE_*` | 30 requests / 60 seconds | Queue and event state-changing operations, per user |
| `RATE_LIMIT_UPLOAD_*` | 5 requests / 60 seconds | Lost & Found image upload and delete, per user |
| `RATE_LIMIT_WRITE_*` | 30 requests / 60 seconds | Other protected state-changing routes for profiles/admin, reports/claims, events, announcements, campuses, notifications, and queue model/alert actions, per user |

Each policy has a configurable `*_REQUESTS` and `*_WINDOW_SECONDS` value.
`RATE_LIMIT_MAX_TRACKED_KEYS` (default 10,000) bounds active in-memory
identity/policy buckets; expired entries are periodically cleaned. Rejections
return HTTP 429 with `Retry-After`, `X-RateLimit-Limit`,
`X-RateLimit-Remaining`, and `X-RateLimit-Reset`. Health/readiness and ordinary
dashboard reads are not rate limited. Auth-v2 registration and login are
handled by the backend.

Set `RATE_LIMIT_ENABLED=false` only for controlled local testing. Counters live
in process memory, reset when the backend restarts, and are not shared across
workers or instances. This is appropriate for the current single-instance
local/demo setup only; it is not distributed or production-scale rate
limiting. Do not rely on it as the sole abuse control for a multi-instance
deployment.

ImageKit variables (`IMAGEKIT_PUBLIC_KEY`, `IMAGEKIT_PRIVATE_KEY`, and
`IMAGEKIT_URL_ENDPOINT`) are needed only for ImageKit-backed image operations.
Store the private key in the hosting platform's secret manager. ImageKit
configuration is only needed for image operations and does not prevent core
API startup. Firebase credentials are needed only by optional FCM or retained
compatibility tooling; do not enable emulator settings in production.

The backend uses `imagekitio` 5.13: initialize `ImageKit` with only the private
key, pass the public key to the upload operation, and pass the URL endpoint to
the signed-URL helper. Private uploads use signed URLs with a 120-second
default expiry. Missing ImageKit configuration is reported when an image
operation is requested and does not prevent application startup. For delivery,
the backend retrieves provider metadata by the stored file ID and signs the
canonical `filePath`; signed URLs are returned only by the authenticated,
campus-scoped report-image endpoint and are not persisted.

## Campus assignment workflow

Campus assignment is an ADMIN-only Auth-v2 operation through
`PUT /api/v1/auth-v2/campuses/{campus_id}/members/{user_id}`. The backend
derives the actor from the PostgreSQL-authenticated session and updates the
PostgreSQL user/campus relationship. Assignment history and audit records are
stored in PostgreSQL.

## Retained Firestore compatibility

Firestore indexes and rules remain only for explicitly gated legacy
compatibility and migration tooling. They are not required to deploy or run
the PostgreSQL application. Review the existing migration/emulator
documentation before any separately authorized compatibility operation.

Do not enable Firebase compatibility routes in production. Do not deploy
Firestore indexes or rules as part of ordinary API/frontend deployment.

## External provider verification

Web Push, FCM, SMTP, and ImageKit mock/unit tests verify application behavior
only; they do not prove delivery to real devices, successful email receipt, or
live image storage. No production Firebase resource access or live push
notification is part of this deployment procedure. Configure and verify
external providers separately with authorized test resources.

## Health endpoints

- `GET /api/v1/health` is a liveness check. It confirms the API process is
  serving and does not depend on FCM.
- `GET /api/v1/ready` checks PostgreSQL in production or when
  `POSTGRES_READY_CHECK_ENABLED=true`. It does not check FCM or return
  credentials or connection details.

Monitoring systems should use liveness to detect process availability and
readiness to decide whether the instance should receive traffic.

## CI and verification status

The backend and frontend workflows run their respective tests, lint, and
builds. Separate emulator jobs exercise retained Firebase compatibility paths
using the dedicated `demo-campusloop-emulator` project on loopback; they do not
verify production Firebase behavior. No production deployment or Firebase
resource change is implied by CI.

## Notification outbox worker

Deploy the PostgreSQL notification worker as a separate supervised process.
It is not a dependency of the API. Start it from the backend directory with:

```powershell
python -m app.workers.notification_outbox_worker
```

Set `APP_COMPONENT=notification-worker`. When no provider is configured, the
worker remains idle without polling PostgreSQL or making network requests.
For Web Push, provide `DATABASE_URL`, `WEB_PUSH_ENABLED=true`, the same
`DEVICE_SUBSCRIPTION_ENCRYPTION_KEY` as the API, the public and private VAPID
keys, `WEB_PUSH_SUBJECT`, and `WEB_PUSH_TIMEOUT_SECONDS` (default 10, range
1–60). Do not expose a worker endpoint or bake credentials into the container
image. Configure
`NOTIFICATION_OUTBOX_BATCH_SIZE`,
`NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS`, and retry/backoff settings based
on workload. PostgreSQL row locks with `SKIP LOCKED` allow concurrent workers.
Claim, stale-lease recovery, delivery, and delivery-record changes share
PostgreSQL transactions. Before each batch, stale `PROCESSING` rows older than
`NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS` are reset to `PENDING` and cleared
of claim metadata. A worker crash rolls back any uncommitted claim.
The fence token is incremented but is not a compare-and-set condition.
Provider and database commits remain non-atomic. Process managers should send SIGTERM for
graceful shutdown. The authenticated ADMIN endpoint is a manual bounded batch
operation, not a scheduler.

Worker `SENT` counts mean the selected provider accepted the send request;
they are not proof of device receipt or display. PostgreSQL state and provider
sends are not atomic, so retries can cause duplicate delivery. Processing is
at least once, not exactly once.

The API readiness endpoint does not monitor the worker. Render's worker
process has no independent health endpoint or heartbeat; use process exit
status and sanitized worker logs to determine whether it is running or idle.
