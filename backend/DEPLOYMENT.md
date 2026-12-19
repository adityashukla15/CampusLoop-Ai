# Backend Deployment Readiness

This document describes configuration and operational requirements for a
future deployment. It does not select a hosting provider or claim that the
backend or Firebase resources have been deployed.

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

Edit `backend\.env` locally with the Firebase project ID and other settings
needed for the features you intend to use. This file is ignored by Git. To use
a Firebase service-account file, place it at
`backend\secrets\firebase-service-account.json` and set the container path in
the current PowerShell process before starting Compose:

```powershell
$env:DOCKER_GOOGLE_APPLICATION_CREDENTIALS = "/run/secrets/firebase-service-account.json"
docker compose up --build -d api
Invoke-WebRequest http://127.0.0.1:8000/api/v1/health
```

The secrets directory is mounted read-only and is not copied into the image.
Ensure the container's non-root UID `10001` can read the mounted credential
file. Without usable Firebase credentials, the API can start and its liveness
check can pass, but Firestore readiness and Firebase-backed operations will
remain unavailable.

For the frontend, create its local build-time settings file if needed:

```powershell
if (-not (Test-Path frontend\.env)) {
    Copy-Item frontend\.env.example frontend\.env
}
```

Set the `VITE_FIREBASE_*` browser configuration in `frontend\.env` if the
Firebase web client is required. These are frontend build-time values, not
backend credentials; never put Firebase Admin or ImageKit private credentials
there. The Compose frontend always uses `/api/v1` as its API base and Nginx
forwards those requests to the API container.

Build and run the local API and frontend together with:

```powershell
docker compose --env-file frontend/.env up --build -d frontend
```

Open `http://127.0.0.1:5173` by default. Change the local port with
`FRONTEND_PORT` in the Compose interpolation environment. The frontend waits
for the API healthcheck. Compose build arguments embed Firebase web-client
configuration into the generated static bundle, so rebuild the frontend after
changing those values. Do not pass backend secrets as build arguments.

Start the notification worker only when Firebase/Firestore and FCM
configuration is ready:

```powershell
docker compose --profile worker up --build -d api notification-worker
docker compose logs -f api notification-worker
```

Stop local containers with `docker compose down`. This preserves the named
`ml-artifacts` volume; do not add `--volumes` if trained artifacts should
remain. Docker Compose does not start Firebase Emulators, deploy cloud
resources, or change any Firebase configuration. The setup introduces no
paid service or external hosting infrastructure.

## Production environment

Set these values in the hosting platform's protected runtime configuration:

| Variable | Production requirement |
| --- | --- |
| `APP_ENV` | `production` |
| `FIREBASE_PROJECT_ID` | Firebase project used by the backend |
| `CORS_ORIGINS` | JSON array containing only the deployed frontend's HTTPS origins |
| `DEBUG` | Omit or set to `false`; production rejects `true` |

Example shape only; replace the origin and project ID with approved values:

```dotenv
APP_ENV=production
FIREBASE_PROJECT_ID=your-production-project-id
CORS_ORIGINS=["https://frontend.example.com"]
DEBUG=false
```

Do not commit real deployment values to `.env`, workflow files, or source
control. Production startup requires ADC to be available to the process.

For Render, `render.yaml` is a provider-independent template: set `FIREBASE_PROJECT_ID`,
`CORS_ORIGINS`, and either secure ADC or `GOOGLE_APPLICATION_CREDENTIALS` in the
Render dashboard. The start command uses Render's `$PORT` and the health check
uses `/api/v1/health`. `CORS_ORIGINS` must be a JSON array containing exact
HTTPS origins. `CORS_PREVIEW_ORIGINS` is optional and also accepts exact HTTPS
preview origins only; do not add wildcard origins.

For Vercel, set `VITE_API_BASE_URL` to the complete HTTPS Render URL including
`/api/v1` in Production and Preview environments as appropriate. Set all
`VITE_FIREBASE_*` values from the same Firebase project used by the backend.
Redeploy after changing build-time variables. `frontend/vercel.json` rewrites
React Router paths to `index.html`; it intentionally does not proxy `/api/v1`
because the frontend uses the configured Render URL directly.

The Vite frontend is configured for `VITE_API_BASE_URL` and Firebase Web SDK
client variables. Development defaults allow `http://localhost:5173` and
`http://127.0.0.1:5173`; production must use only the exact HTTPS frontend
origin(s) in `CORS_ORIGINS`. The frontend must send Firebase ID tokens as
Bearer credentials and must never receive Firebase Admin or ImageKit private
credentials.
Prefer the hosting platform's workload identity/service identity and Google
Application Default Credentials. Do not copy service-account keys into the
repository or print credentials in logs. `GOOGLE_APPLICATION_CREDENTIALS` is
supported for environments that securely mount a credential file, but is not
required when ADC is available.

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
requests by method/status, request latency totals/maxima, the most recent
Firestore readiness result, and ML-versus-fallback prediction counts. It does
not include request paths, identities, or credential data. The endpoint is
unauthenticated and is intended for local/demo monitoring; restrict access at
the network boundary before exposing it beyond a trusted environment. Metrics
reset on process restart and are not shared across API instances.

`GET /api/v1/ready` actively checks Firestore and updates the process-local
Firestore readiness metric. `/api/v1/health` remains a lightweight liveness
check. The dedicated notification worker emits structured batch outcome and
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
routes use the verified Firebase UID; authentication verification/profile-sync
requests use the socket peer IP so invalid-token attempts are also counted.
Arbitrary `X-Forwarded-For` and `Forwarded` headers are ignored. If a trusted
reverse proxy is added later, configure trust at the server/proxy boundary
rather than accepting client-supplied forwarding headers.

Defaults are configured in `.env.example`:

| Policy | Default limit | Applies to |
| --- | --- | --- |
| `RATE_LIMIT_AUTH_*` | 10 requests / 60 seconds | `POST /api/v1/auth/verify` and `/api/v1/auth/profile/sync`, per socket IP |
| `RATE_LIMIT_QUEUE_WRITE_*` | 30 requests / 60 seconds | Queue create/join/cancel/serve/complete/update/pause and event register/cancel, per user |
| `RATE_LIMIT_UPLOAD_*` | 5 requests / 60 seconds | Lost & Found image upload and delete, per user |
| `RATE_LIMIT_WRITE_*` | 30 requests / 60 seconds | Other protected state-changing routes for profiles/admin, reports/claims, events, announcements, campuses, notifications, and queue model/alert actions, per user |

Each policy has a configurable `*_REQUESTS` and `*_WINDOW_SECONDS` value.
`RATE_LIMIT_MAX_TRACKED_KEYS` (default 10,000) bounds active in-memory
identity/policy buckets; expired entries are periodically cleaned. Rejections
return HTTP 429 with `Retry-After`, `X-RateLimit-Limit`,
`X-RateLimit-Remaining`, and `X-RateLimit-Reset`. Health/readiness and ordinary
dashboard reads are not rate limited. Firebase sign-in itself is performed by
the frontend Firebase Auth SDK; this backend has no password-login endpoint.

Set `RATE_LIMIT_ENABLED=false` only for controlled local testing. Counters live
in process memory, reset when the backend restarts, and are not shared across
workers or instances. This is appropriate for the current single-instance
local/demo setup only; it is not distributed or production-scale rate
limiting. Do not rely on it as the sole abuse control for a multi-instance
deployment.

ImageKit variables (`IMAGEKIT_PUBLIC_KEY`, `IMAGEKIT_PRIVATE_KEY`, and
`IMAGEKIT_URL_ENDPOINT`) are needed only for ImageKit-backed image operations.
Store the private key in the hosting platform's secret manager. The Firebase
Auth and Firestore APIs require network access to the configured Firebase
project; push delivery uses Firebase Cloud Messaging. Do not enable emulator
settings in production.

The backend uses `imagekitio` 5.13: initialize `ImageKit` with only the private
key, pass the public key to the upload operation, and pass the URL endpoint to
the signed-URL helper. Private uploads use signed URLs with a 120-second
default expiry. Missing ImageKit configuration is reported when an image
operation is requested and does not prevent application startup. For delivery,
the backend retrieves provider metadata by the stored file ID and signs the
canonical `filePath`; signed URLs are returned only by the authenticated,
campus-scoped report-image endpoint and are not persisted.

## Campus assignment workflow

Campus assignment is an ADMIN-only operation through
`PUT /api/v1/campuses/{campus_id}/members/{uid}`. The backend derives the
actor UID from the verified Firebase profile and transactionally updates the
user document's `campusId` field only after verifying the campus and target
user exist and the campus is active.

Reassignment writes an audit document to `campus_assignment_audit` containing:

- `action`
- `actorUid`
- `targetUid`
- `previousCampusId`
- `newCampusId`
- `campusId`
- `createdAt`

Student profile responses expose `campus_id`, `campus_name`, and
`campus_is_active`. The profile update schema rejects client-supplied campus
fields. Student sessions poll profile data every 30 seconds so assignment
status can update without logout/login.

## Firestore indexes

Review the query index manifest before applying it to the intended project.
Deployment is explicit and must be performed by an authorized operator:

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
firebase deploy --only firestore:indexes --project <approved-firebase-project-id>
```

This repository does not deploy indexes automatically. Do not use a production
project ID for local emulator tests.

## Firestore Security Rules

The repository's `firestore.rules` is deny-by-default. The current frontend
uses Firebase Auth for identity and accesses CampusLoop data through the
FastAPI API, so no direct client Firestore permissions are needed. Backend
Firebase Admin SDK operations bypass Firestore Rules; continue enforcing
authentication, role, ownership, and campus authorization in API services.

Do not deploy rules as part of this change. A future rules deployment must be
an explicit approved operation targeting the intended Firebase project.
Validate changes locally with the Firestore Emulator rules tests described in
`FIRESTORE_INDEXES.md`.

## Live verification and remaining external setup

The Phase 6 local verification checkpoint made one approved, isolated
Firestore Admin SDK test document and one synthetic private ImageKit upload;
the exact test-owned resources were removed after verification. No existing
user/application data was changed, and no notification was sent. These checks
do not establish full production readiness.

Live Firebase Authentication signup/login and authenticated API checks remain
pending a dedicated consented test account, password, and Firebase web API
configuration. Live FCM send remains pending a dedicated test-device token.
The current frontend does not implement browser VAPID/service-worker push;
the Notifications UI reports that live browser delivery is not enabled.
Mocked/unit tests do not prove external delivery.

Campus assignment is implemented as an ADMIN-only operation. A live assignment
changes user/campus data and requires a separately approved test target and
authorized administrator; it was not part of the isolated Phase 6 checks.

## Health endpoints

- `GET /api/v1/health` is a liveness check. It confirms the API process is
  serving and does not depend on Firebase.
- `GET /api/v1/ready` checks Firestore with a bounded, read-only query. It
  returns a non-success status when Firestore is unavailable and does not
  return credentials or connection details.

Monitoring systems should use liveness to detect process availability and
readiness to decide whether the instance should receive traffic.

## CI and verification status

`.github/workflows/backend-ci.yml` runs compilation and the normal backend
suite; `.github/workflows/frontend-ci.yml` runs frontend tests, lint, and
build. Both run on pull requests and pushes to `main`. A separate backend CI
job starts Firestore Emulator with the dedicated `demo-campusloop-emulator`
project and runs the opt-in emulator integration and rules tests. The
workflows do not require production Firebase credentials.

The local normal backend suite and Firestore/Auth Emulator integration suite
have been run in this worktree. The emulator tests use the dedicated
`demo-campusloop-emulator` project on loopback and do not verify production
Firebase behavior. GitHub Actions has not run this workflow unless a
corresponding workflow run is reported separately. No production deployment or
production Firebase resource change is implied by these checks.

## Notification outbox worker

Deploy the notification worker as a separate supervised process alongside the
API (for example, as a separate Kubernetes Deployment or equivalent managed
worker service). Start it from the backend directory with:

```powershell
python -m app.workers.notification_outbox_worker
```

Provide the same protected production configuration and ADC/workload identity
as the API. Do not expose a worker endpoint or bake credentials into the
container image. Configure `NOTIFICATION_OUTBOX_BATCH_SIZE`,
`NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS`, retry/backoff settings, and
`NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS` based on workload and maximum
expected processing duration. Firestore transaction claims and claim-token
fencing allow multiple replicas; stale processing jobs can be recovered after
the lease interval. Process managers should send SIGTERM for graceful
shutdown. The existing authenticated ADMIN endpoint remains available for a
manual bounded batch, but is not the scheduler.

Worker `SENT` counts mean FCM accepted the send request; they are not proof of
device receipt or display. Delivery records and leases provide at-least-once
behavior, not exactly-once delivery.
