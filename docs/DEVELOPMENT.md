# Development Guide

## Prerequisites

- Windows PowerShell examples below; adapt paths and activation commands for
  other operating systems.
- Python 3.12.
- Node.js 24.12 or newer and npm.
- Firebase project configuration and credentials for Firebase-backed use.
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

The API can start without Firebase credentials, but Firebase-backed routes
will not work and readiness will report Firestore unavailable. Configure an
approved Firebase project or use the isolated emulator setup for those
features.

## Architecture overview

```text
React/Vite browser
  ├─ Firebase Auth Web SDK: signup, login, and ID-token refresh
  └─ Axios + Firebase ID token ──> FastAPI /api/v1
                                     ├─ token validation and role/campus checks
                                     ├─ Firebase Admin SDK ──> Firestore
                                     ├─ ImageKit private report-image operations
                                     └─ notification outbox ──> optional worker ──> FCM

Queue prediction service ──> checksummed local model artifacts
                         └─> baseline fallback when no approved model is usable
```

The frontend uses Firebase Auth for identity and sends application requests
through FastAPI; it does not access Firestore directly. Firestore Security
Rules deny direct client operations. Admin SDK calls bypass those rules, so
the API remains responsible for authorization, ownership, and campus
isolation. Review [backend/NOTIFICATION_OUTBOX.md](../backend/NOTIFICATION_OUTBOX.md)
for worker retry and delivery semantics.

## Environment configuration

### Backend: `backend/.env`

Start from `backend/.env.example`. The backend loads `.env` from its working
directory (normally `backend`). The main variables are:

| Variable(s) | Purpose |
|---|---|
| `APP_ENV`, `DEBUG`, `LOG_LEVEL` | Runtime mode, safe debug behavior, log level. |
| `API_V1_PREFIX` | API prefix; defaults to `/api/v1`. |
| `FRONTEND_URL`, `CORS_ORIGINS` | Allowed browser origins. Local defaults are localhost Vite origins; production requires exact HTTPS origins. |
| `FIREBASE_PROJECT_ID` | Firebase project used by the backend. |
| `GOOGLE_APPLICATION_CREDENTIALS` | Optional service-account file path for local use; relative paths resolve from the backend directory. Prefer ADC/workload identity where available. |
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
| `VITE_API_BASE_URL` | Production FastAPI URL including `/api/v1`, for example `https://your-render-service.onrender.com/api/v1`. Local development defaults to `http://127.0.0.1:8000/api/v1`. |
| `VITE_FIREBASE_API_KEY` | Firebase Web SDK client configuration. |
| `VITE_FIREBASE_AUTH_DOMAIN` | Firebase Web SDK client configuration. |
| `VITE_FIREBASE_PROJECT_ID` | Firebase Web SDK client configuration. |
| `VITE_FIREBASE_STORAGE_BUCKET` | Firebase Web SDK client configuration. |
| `VITE_FIREBASE_MESSAGING_SENDER_ID` | Firebase Web SDK client configuration. |
| `VITE_FIREBASE_APP_ID` | Firebase Web SDK client configuration. |

`VITE_*` values are compiled into browser code and are not secret storage.
Never put Firebase Admin credentials, ImageKit private keys, passwords, or
service-account JSON in the frontend environment.

If frontend environment values change, restart Vite. Its configured API base
URL should match the backend host and port, and its browser origin must be
included in backend `CORS_ORIGINS`.

## API overview

FastAPI generates the complete interactive schema at `/docs` and
`/openapi.json`. The API prefix defaults to `/api/v1`.

| Resource | Common operations |
|---|---|
| Authentication/profile | `/auth/me`, `/auth/verify`, `/auth/profile`, `/auth/profile/sync` |
| Administration | `/admin/users`, `/admin/users/{uid}`; protected admin listing and updates |
| Campuses | `/campuses`, `/campuses/{campus_id}`, `/campuses/{campus_id}/members/{uid}` |
| Queues | `/queues`, `/queues/{queue_id}`, `/queues/{queue_id}/entries`, `/queues/my-entries`, entry lifecycle, status, analytics, insights, pause, alerts, and model training |
| Events | `/events`, event lifecycle, attendee listing, registration/cancellation/status, and admin registration-count reconciliation |
| Lost & Found | `/lost-found/reports`, report images, claims, review/cancellation, and match suggestions |
| Announcements | `/announcements`, announcement updates, publish, and archive |
| Notifications | `/notifications`, read/unread state, preferences, device registration/removal, and an authenticated admin outbox operation |
| Operations | `/health` (liveness), `/ready` (Firestore readiness), `/metrics` (aggregate local metrics) |

Most application routes require a Firebase bearer token and an active CampusLoop
profile. Role, ownership, and campus restrictions are enforced by the backend;
the OpenAPI schema and [FRONTEND_INTEGRATION.md](../FRONTEND_INTEGRATION.md)
describe the current frontend contract. The metrics endpoint is unauthenticated
and intended for local/demo use; restrict it at the network boundary before
exposing the API outside a trusted environment.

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

The normal backend suite does not require external Firebase credentials.
Firebase emulator integration tests are opt-in. The guarded procedure,
isolated project ID (`demo-campusloop-emulator`), ports, and rules tests are
documented in [backend/FIRESTORE_INDEXES.md](../backend/FIRESTORE_INDEXES.md).
The fixture rejects non-loopback emulator hosts and unexpected Firebase
projects. Do not point automated tests at production Firebase.

## Troubleshooting

| Symptom | Checks |
|---|---|
| Frontend says Firebase configuration is missing | Confirm the `frontend/.env` file uses the documented `VITE_FIREBASE_*` names, then restart Vite. Never solve this by putting Admin credentials in the frontend. |
| Browser reports a CORS error | Confirm `VITE_API_BASE_URL` points to the running API and the browser origin is listed in backend `CORS_ORIGINS`. The backend allows only its configured origins. |
| API returns `401` | Sign in through Firebase Auth and ensure requests carry the current Firebase ID token. The frontend Axios client obtains it from the active session. |
| API returns `404` for a profile or `403` for access | Profile sync is separate from authentication. Confirm the profile is active and the required role/campus assignment is present; do not edit roles or campus fields from a student profile update. |
| API returns `429` | Observe `Retry-After`. Limits are process-local and per-user or per-socket-IP by policy. `RATE_LIMIT_ENABLED=false` is for controlled local tests only. |
| `/health` succeeds but `/ready` returns `503` | Liveness only checks that the API process serves requests. Readiness performs a Firestore query; verify project ID, ADC/service-account file readability, network access, and emulator hosts. |
| Emulator tests are skipped | They are opt-in. Follow `backend/FIRESTORE_INDEXES.md`, start Auth and Firestore emulators on the configured loopback ports, and set `RUN_FIRESTORE_EMULATOR_TESTS=1` for the integration run. |
| Firestore reports a missing index | Review the exact application query and `backend/firestore.indexes.json`. Index deployment is a separate explicit operation; tests do not deploy indexes. |
| Lost & Found image operation returns a configuration error | Check backend-only ImageKit keys and URL endpoint. Do not place the private key in frontend settings. |
| Notifications persist but no push arrives | The background worker is a separate process; verify it is running and FCM is configured. Provider `SENT` means accepted by FCM, not confirmed device receipt. Browser Web Push/VAPID setup is not implemented. |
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
