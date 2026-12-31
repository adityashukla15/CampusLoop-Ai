# Development Guide

## Prerequisites

- Windows PowerShell examples below; adapt paths and activation commands for
  other operating systems.
- Python 3.12.
- Node.js 24.12 or newer and npm.
- PostgreSQL for backend feature work.
- Firebase Admin dependencies only for legacy compatibility, emulator tests,
  Firestore migration tooling, or FCM delivery.
- Java and Firebase CLI only when running the Firebase Emulator tests.
- Docker Desktop only for the optional local container setup.

## Local setup

From the repository root:

```powershell
if (-not (Test-Path backend\.env)) {
    Copy-Item backend\.env.example backend\.env
}
if (-not (Test-Path frontend\.env)) {
    Copy-Item frontend\.env.example frontend\.env
}

Set-Location backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Configure the two environment files as described below. Keep both local and
untracked; do not replace an existing file without preserving its values.

Start the backend from a terminal:

```powershell
Set-Location (git rev-parse --show-toplevel)
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Start the frontend from another terminal:

```powershell
Set-Location (git rev-parse --show-toplevel)
Set-Location frontend
npm ci
npm run dev
```

Typical local URLs:

| Component | URL |
|---|---|
| Vite frontend | `http://localhost:5173` |
| FastAPI API | `http://127.0.0.1:8000/api/v1` |
| OpenAPI UI | `http://127.0.0.1:8000/docs` |
| Liveness | `http://127.0.0.1:8000/api/v1/health` |
| Readiness | `http://127.0.0.1:8000/api/v1/ready` |
| Local metrics | `http://127.0.0.1:8000/api/v1/metrics` |

The application uses Auth-v2 and PostgreSQL routes. The core API and
provider-independent Web Push do not require Firebase credentials. The browser
uses the standard Push API and only requests permission after user action.
Legacy compatibility routes are enabled by default only in `APP_ENV=testing`;
development can opt in with `FIREBASE_COMPATIBILITY_ROUTES_ENABLED=true`.
Install `requirements-firebase.txt` only for those routes, Firestore migration
tooling, or the optional FCM adapter. Production API and standard worker builds
install `requirements.txt`.

## Architecture overview

```text
React/Vite browser
  └─ Auth-v2 access token + refresh/CSRF cookies ──> FastAPI /api/v1/auth-v2
                                                       ├─ PostgreSQL identity, sessions, and features
                                                       ├─ role and campus authorization
                                                       ├─ optional ImageKit private-image operations
                                                       └─ PostgreSQL notification outbox ──> provider adapter worker

Queue prediction service ──> checksummed local model artifacts
                         └─> baseline fallback when no approved model is usable
```

The frontend uses FastAPI/Auth-v2 for application identity and data and does
not access Firestore. Browser push uses the standard Web Push APIs. Production
registers only PostgreSQL-backed routes. Legacy Firebase routes remain
available to development/testing compatibility and migration tooling, not
production traffic. Review [NOTIFICATIONS.md](./NOTIFICATIONS.md) for push
setup and [FCM_CONFIGURATION.md](./FCM_CONFIGURATION.md) for the optional FCM
adapter.

## Environment configuration

### Backend: `backend/.env`

Start from `backend/.env.example`. The backend loads `.env` from its working
directory (normally `backend`). The main variables are:

| Variable(s) | Purpose |
|---|---|
| `APP_ENV`, `DEBUG`, `LOG_LEVEL` | Runtime mode, safe debug behavior, log level. |
| `API_V1_PREFIX` | API prefix; defaults to `/api/v1`. |
| `FRONTEND_URL`, `CORS_ORIGINS` | Allowed browser origins. Local defaults are localhost Vite origins; production requires exact HTTPS origins. |
| `AUTH_V2_ENABLED`, `AUTH_V2_*_SECRET`, `AUTH_V2_COOKIE_SECURE`, `AUTH_V2_COOKIE_SAMESITE` | First-party PostgreSQL authentication settings. Production requires separate strong secrets and Secure cookies; use `SameSite=None` for the separate Vercel/Render origins. |
| `DATABASE_URL`, `DEVELOPMENT_DATABASE_URL`, `TEST_DATABASE_URL` | Async PostgreSQL connection URLs. Keep test and development databases separate. |
| `SMTP_*` | Password-reset delivery. Production requires a host, sender, and TLS; keep credentials in a secret manager. |
| `WEB_PUSH_ENABLED`, `WEB_PUSH_PUBLIC_KEY` | Optional standard Web Push registration settings; the API public key is not secret. |
| `WEB_PUSH_PRIVATE_KEY`, `WEB_PUSH_SUBJECT` | Worker-only VAPID signing configuration; keep the private key in a secret manager. |
| `DEVICE_SUBSCRIPTION_ENCRYPTION_KEY` | Shared API/worker encryption key for stored subscriptions. Keep it unchanged while existing device rows use it. |
| `FCM_ENABLED`, `FCM_DEVICE_TOKEN_ENCRYPTION_KEY` | Optional FCM adapter and legacy encrypted-token compatibility settings. |
| `FIREBASE_COMPATIBILITY_ROUTES_ENABLED` | Optional legacy route exposure; defaults off except in testing and is rejected in production. |
| `FIREBASE_PROJECT_ID`, `GOOGLE_APPLICATION_CREDENTIALS` | Needed only by the enabled FCM worker or separately enabled legacy compatibility/migration tools. Not required by the core API. |
| `USE_FIREBASE_EMULATORS`, `FIRESTORE_EMULATOR_HOST`, `FIREBASE_AUTH_EMULATOR_HOST` | Local emulator settings only. Never enable emulator hosts in production. |
| `RATE_LIMIT_ENABLED`, `RATE_LIMIT_*` | In-memory API limits. Counters reset on process restart and are not shared across instances. |
| `NOTIFICATION_OUTBOX_*` | Worker batch size, poll interval, retry/backoff, and stale-claim settings. |
| `ML_ARTIFACTS_DIR` | Writable local directory for versioned queue model artifacts. |
| `IMAGEKIT_PUBLIC_KEY`, `IMAGEKIT_PRIVATE_KEY`, `IMAGEKIT_URL_ENDPOINT`, `IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS` | Optional private-image integration. Keep the private key on the backend only. |

See the example file for every setting and its default. Do not copy real
credentials into source control, logs, command-line arguments, or Docker
images. The ignored `backend/secrets/` directory can hold local test
credentials; avoid using production service accounts for local development.

### Frontend: `frontend/.env`

Start from `frontend/.env.example`:

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | API base or prefix. Use `/api/v1` locally (Vite proxies to `http://127.0.0.1:8000`) and in Vercel production (Vercel proxies to Render) so auth cookies stay first-party. The client appends `/api/v1` if needed. |
| `VITE_WEB_PUSH_PUBLIC_KEY` | Optional public VAPID key used for standard browser Web Push. It is public, not a secret. |
`VITE_*` values are compiled into browser code and are not secret storage.
Never put backend secrets, ImageKit private keys, SMTP passwords, or service
account JSON in the frontend environment.

If frontend environment values change, restart Vite. Its configured API base
URL should match the backend host and port, and its browser origin must be
included in backend `CORS_ORIGINS`.

## API overview

FastAPI generates the complete interactive schema at `/docs` and
`/openapi.json`. The API prefix defaults to `/api/v1`.

| Resource | Common operations |
|---|---|
| Authentication/profile | `/auth-v2/*` registration, login, refresh, password reset, and current user |
| Administration | `/admin/users`, `/admin/users/{uid}`; protected admin listing and updates |
| Campuses | `/campuses`, `/campuses/{campus_id}`, `/auth-v2/campuses/{campus_id}/members/{user_id}` |
| Queues | `/queues`, `/queues/{queue_id}`, `/queues/{queue_id}/entries`, `/queues/my-entries`, entry lifecycle, status, analytics, insights, pause, alerts, and model training |
| Events | `/events`, event lifecycle, attendee listing, registration/cancellation/status, and admin registration-count reconciliation |
| Lost & Found | `/lost-found/reports`, report images, claims, review/cancellation, and match suggestions |
| Announcements | `/announcements`, announcement updates, publish, and archive |
| Notifications | `/notifications`, read/unread state, preferences, device registration/removal, and an authenticated admin outbox operation |
| Operations | `/health` (liveness), `/ready` (production PostgreSQL readiness), `/metrics` (aggregate local metrics) |

Production application routes require a backend-issued bearer access token
and an active PostgreSQL session. Authorization, ownership, and campus
restrictions are enforced by the backend. Development/testing may also expose
the retained Firebase compatibility routes. The metrics endpoint is
unauthenticated and should be restricted at the network boundary before
external exposure.

## Bounded lists and queue maintenance

Audited list endpoints accept an optional `limit` and `start_after` query
parameter. Limits are capped per route. `start_after` is the document ID of the
last item from the previous page; the response remains the existing array or
wrapper shape, and no response envelope change is required. Cursors are
validated against the current query scope; invalid or out-of-scope cursors
return HTTP 400. This is available on queue, campus, announcement, event and
attendee, admin-user, notification and device, and Lost & Found report and
claim lists. Clients should stop when a page is shorter than the requested
limit.

Queue counters can be inspected with the admin-only
`POST /api/v1/queues/{queue_id}/reconcile-counters` endpoint. An omitted
`apply` value (or `{"apply": false}`) is report-only. Repair requires
`{"apply": true}` explicitly. The operation scans at most 5,000 queue entries;
an incomplete scan cannot repair. Repair checks that the stored counter did not
change during the operation and records an audit entry. If it reports a
concurrency conflict, rerun the report before deciding whether to repair.

## Testing and quality checks

Backend, from the `backend` directory:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Frontend, from the `frontend` directory:

```powershell
npm ci
npm test
npm run lint
npm run build
```

Campus PostgreSQL integration tests use only a disposable PostgreSQL database.
After starting the test database and applying Alembic migrations, run from
`backend`:

```powershell
$env:APP_ENV = "testing"
$env:TEST_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:55436/campusloop_test"
$env:RUN_POSTGRES_MODEL_TESTS = "1"
..\.venv\Scripts\python.exe -m pytest -q tests/test_campuses_v2_postgres.py
```

Playwright campus E2E requires that disposable PostgreSQL database, migrations,
and a local auth-v2 backend are already running. Set `CAMPUS_E2E_ADMIN_EMAIL`
and `CAMPUS_E2E_ADMIN_PASSWORD`, then seed a test admin from `backend` (the
helper refuses non-testing environments and database names without `test`):

```powershell
$env:APP_ENV = "testing"
$env:TEST_DATABASE_URL = "postgresql+asyncpg://postgres:postgres@127.0.0.1:55436/campusloop_test"
$env:CAMPUS_E2E_ADMIN_EMAIL = "campus-admin-test@example.com"
$env:CAMPUS_E2E_ADMIN_PASSWORD = Read-Host "Test admin password"
..\.venv\Scripts\python.exe tests/seed_campus_e2e_admin.py
```

Start the backend with local test secrets and CORS allowing `http://127.0.0.1:5173`,
and set `RATE_LIMIT_ENABLED=false` only for this isolated local E2E process so
repeated browser-auth requests do not exhaust the in-memory IP limit. Then run
from `frontend`:

```powershell
$env:VITE_API_BASE_URL = "http://127.0.0.1:18001/api/v1"
$env:CAMPUS_E2E_ADMIN_EMAIL = "campus-admin-test@example.com"
$env:CAMPUS_E2E_ADMIN_PASSWORD = Read-Host "Test admin password"
npm run test:e2e
```

The E2E browser signs up a disposable student, creates a campus as ADMIN,
assigns the student, and checks dashboard campus visibility after reload. Never
point these tests at a production database.

The normal backend suite does not require external Firebase credentials.
Firebase emulator integration tests are opt-in. The guarded procedure,
isolated project ID (`demo-campusloop-emulator`), ports, and rules tests are
documented in [backend/FIRESTORE_INDEXES.md](../backend/FIRESTORE_INDEXES.md).
The fixture rejects non-loopback emulator hosts and unexpected Firebase
projects. Do not point automated tests at production Firebase.

## Troubleshooting

| Symptom | Checks |
|---|---|
| Push setup is unavailable | Confirm `WEB_PUSH_ENABLED`, the API public VAPID key, and frontend `VITE_WEB_PUSH_PUBLIC_KEY` are set consistently. Push permission is requested only after the user selects enable. Never put private VAPID or Admin credentials in the frontend. |
| Browser reports a CORS error | For direct API URLs, confirm the browser origin is listed in backend `CORS_ORIGINS`. For `/api/v1`, check the Vite or Vercel proxy target and keep the backend allowlist exact. |
| API returns `401` | Sign in through Auth-v2 and ensure requests carry the current backend access token and session cookies. |
| API returns `404` for a profile or `403` for access | Confirm the PostgreSQL account is active and the required role/campus assignment is present; do not edit roles or campus fields from a student profile update. |
| API returns `429` | Observe `Retry-After`. Limits are process-local and per-user or per-socket-IP by policy. `RATE_LIMIT_ENABLED=false` is for controlled local tests only. |
| `/health` succeeds but `/ready` returns `503` | Liveness only checks that the API process serves requests. Readiness checks PostgreSQL in production or when `POSTGRES_READY_CHECK_ENABLED=true`; verify the database service and connection configuration without sharing connection strings. |
| Emulator tests are skipped | They are opt-in. Follow `backend/FIRESTORE_INDEXES.md`, start Auth and Firestore emulators on the configured loopback ports, and set `RUN_FIRESTORE_EMULATOR_TESTS=1` for the integration run. |
| Firestore reports a missing index | Review the exact application query and `backend/firestore.indexes.json`. Index deployment is a separate explicit operation; tests do not deploy indexes. |
| Lost & Found image operation returns a configuration error | Check backend-only ImageKit keys and URL endpoint. Do not place the private key in frontend settings. |
| Notifications persist but no push arrives | Push is optional. Verify Web Push is enabled, the worker has its private VAPID configuration and matching subscription-encryption key, and the worker is running. Provider `SENT` means accepted by the push service, not confirmed device receipt. |
| Queue wait source is `fallback` | No approved model may be available or usable. Check `ML_ARTIFACTS_DIR` permissions and artifact integrity; the baseline predictor is the intentional fallback. |
| Docker Compose cannot connect to the engine | Start Docker Desktop and ensure its Linux container engine is available. `docker compose config --quiet` validates configuration without starting containers. |
| Production build reports a large chunk | Vite currently emits a bundle-size advisory. It does not fail the build; route-level splitting is tracked separately in P2. |

## Local Docker

The optional, non-deploying local container setup is in root `compose.yaml`.
It binds the API and Nginx-served frontend to loopback; the frontend proxies
same-origin `/api/v1` requests to the API, and the notification worker is
opt-in. Configure local backend settings in `backend/.env` and frontend
build-time settings in `frontend/.env` as described in
[backend/DEPLOYMENT.md](../backend/DEPLOYMENT.md). No cloud resources or
external hosting infrastructure are created by the Compose configuration.
