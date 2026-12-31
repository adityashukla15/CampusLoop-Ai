# CampusLoop AI

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](./LICENSE)
[![Backend CI](https://github.com/adityashukla15/CampusLoop-Ai/actions/workflows/backend-ci.yml/badge.svg)](https://github.com/adityashukla15/CampusLoop-Ai/actions/workflows/backend-ci.yml)
[![Frontend CI](https://github.com/adityashukla15/CampusLoop-Ai/actions/workflows/frontend-ci.yml/badge.svg)](https://github.com/adityashukla15/CampusLoop-Ai/actions/workflows/frontend-ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)

CampusLoop AI is a campus-services application for students and campus
operations teams. It brings queue management, campus announcements and events,
Lost & Found, and notifications together behind one role-aware web application.
Its primary application data and Auth-v2 identity are stored in PostgreSQL.

> **Demo:** [campus-loop-ai-eta.vercel.app](https://campus-loop-ai-eta.vercel.app).
> Availability and deployed revision have not been independently verified as
> part of this documentation update.

## Contents

- [Why CampusLoop](#why-campusloop)
- [Features and user journeys](#features-and-user-journeys)
- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [Technology](#technology)
- [API overview](#api-overview)
- [Repository layout](#repository-layout)
- [Local setup](#local-setup)
- [Configuration](#configuration)
- [Security and data boundaries](#security-and-data-boundaries)
- [Testing and CI](#testing-and-ci)
- [Deployment and operations](#deployment-and-operations)
- [Current limitations and possible next steps](#current-limitations-and-possible-next-steps)
- [Documentation](#documentation)
- [License and author](#license-and-author)

## Why CampusLoop

Students often have to check multiple places to learn about campus events,
announcements, service queues, or items that have been lost or found. CampusLoop
provides a central interface for those tasks, while campus staff, faculty, and
administrators can publish information and manage campus services according to
their assigned roles.

The application is intended to make campus processes easier to discover and
operate. Queue estimates are advisory; providers and integrations remain
dependent on environment configuration.

## Features and user journeys

- **Queues:** Students can view campus queues, join an active queue, and follow
  their position and estimated wait. Staff and administrators manage queues and
  their lifecycle. A queue mutation is serialized against its PostgreSQL
  counter to allocate tokens safely.
- **Queue estimates:** The PostgreSQL queue path can use a compatible,
  approved local model artifact; it falls back to a deterministic estimate when
  an artifact is unavailable or invalid. Estimates are not guarantees.
- **Events:** Campus users can discover published events, register or cancel
  their registration, and receive event-related notifications. Faculty, staff,
  and administrators can manage events within their campus scope.
- **Announcements:** Authorized campus roles can create and publish
  announcements with categories, priority, audience roles, and optional expiry.
- **Lost & Found:** Users can submit lost or found reports and claims.
  Suggestions use text similarity plus category, location, and date factors.
  Private report images use ImageKit when configured.
- **Campus administration:** Administrators manage campuses, account roles and
  status, and campus assignments. A new self-registered student does not receive
  a campus assignment automatically.
- **Notifications:** In-app notification records and delivery work are stored
  in PostgreSQL. A separately runnable worker can deliver through configured
  Web Push or optional FCM adapters.
- **Authentication:** Auth-v2 supports registration, login, refresh, logout,
  sessions, profile management, and password reset.

### Typical workflows

```mermaid
flowchart TD
    Signup[Student registers] --> Account[Active STUDENT account in PostgreSQL]
    Account --> Assignment[Administrator assigns campus when appropriate]
    Assignment --> Browse[Student browses campus services]
    Browse --> Queue[Join queue and follow wait estimate]
    Browse --> Event[Register for published event]
    Browse --> LostFound[Post or search Lost and Found reports]
    Staff[Faculty or staff] --> Publish[Publish campus events and announcements]
    Publish --> Browse
    Queue --> Notice[Notification saved to PostgreSQL]
    Event --> Notice
    Notice --> Worker[Optional delivery worker and provider]
```

### Screenshots

No standalone application screenshots are currently tracked in the repository.
The checked-in images are application/brand assets rather than verified
screenshots. Add authentic captures here when available; do not use mockups as
evidence of a deployed feature.

## Architecture

```mermaid
flowchart LR
    Browser[React and Vite browser] -->|/api/v1| Proxy[Vite dev proxy or Vercel rewrite]
    Proxy --> API[FastAPI]
    API --> PG[(PostgreSQL)]
    API -. private images when configured .-> ImageKit[ImageKit]
    API --> Outbox[(Notification outbox)]
    Worker[Notification worker] --> Outbox
    Worker -. configured delivery .-> Push[Web Push or optional FCM]
    API --> SMTP[SMTP password-reset mail]
    API --> Models[Approved local queue model artifacts]
```

- **Browser and API:** The React SPA calls the versioned FastAPI API. Vite
  proxies `/api` during local development. The Vercel rewrite forwards
  `/api/v1/*` to the Render API so browser API calls can use the frontend
  origin.
- **Persistence:** Async SQLAlchemy and `asyncpg` connect the API to PostgreSQL.
  Alembic manages schema revisions. PostgreSQL stores accounts, campuses,
  queues, content, registrations, claims, notification preferences, and the
  notification outbox.
- **Auth-v2:** The API issues short-lived access tokens and HttpOnly refresh
  cookies. Refresh cookies are protected by CSRF validation. Refresh tokens are
  rotated and stored as hashes; the API reloads current user/session state from
  PostgreSQL.
- **Campus authorization:** Protected API operations apply role, ownership,
  and campus-scope checks on the server. Client-side route visibility is not an
  authorization boundary.
- **Optional services:** SMTP is used for password-reset delivery; ImageKit
  stores private Lost & Found images; Web Push and FCM are optional delivery
  adapters. Core API startup and in-app notification persistence do not require
  those providers.

### Data model at a glance

The diagram shows central PostgreSQL relationships, not every column or
constraint.

```mermaid
erDiagram
    CAMPUSES ||--o{ USERS : assigns
    USERS ||--o{ AUTH_SESSIONS : owns
    AUTH_SESSIONS ||--o{ REFRESH_TOKENS : rotates
    CAMPUSES ||--o{ QUEUES : contains
    QUEUES ||--o| QUEUE_COUNTERS : counts
    QUEUES ||--o{ QUEUE_ENTRIES : serves
    USERS ||--o{ QUEUE_ENTRIES : joins
    CAMPUSES ||--o{ EVENTS : hosts
    EVENTS ||--o{ EVENT_REGISTRATIONS : accepts
    USERS ||--o{ EVENT_REGISTRATIONS : registers
    CAMPUSES ||--o{ ANNOUNCEMENTS : publishes
    CAMPUSES ||--o{ LOST_FOUND_REPORTS : scopes
    USERS ||--o{ LOST_FOUND_REPORTS : reports
    LOST_FOUND_REPORTS ||--o{ LOST_FOUND_CLAIMS : receives
    LOST_FOUND_REPORTS ||--o{ LOST_FOUND_IMAGES : may_have
    USERS ||--o{ NOTIFICATIONS : receives
    NOTIFICATIONS ||--o{ NOTIFICATION_OUTBOX : queues
    USERS ||--o{ USER_DEVICES : registers
```

### Queue prediction lifecycle

The serving path constructs features from queue load, estimated service time,
UTC hour, and weekday. A selected model is loaded only when its registry
metadata, feature contract, and checksum validate. Otherwise the baseline
estimate is used. The existing model-training route is part of the retained
Firebase compatibility API and reads historical Firestore queue records; it is
not registered in production. A PostgreSQL-backed online model-training
workflow is not currently implemented.

## Technology

| Area | Technologies |
|---|---|
| Frontend | React 19, JavaScript, Vite, Tailwind CSS, React Router, TanStack Query, Axios, React Hook Form, Zod |
| API | Python 3.12, FastAPI, Pydantic, Uvicorn |
| Data and migrations | PostgreSQL 16, SQLAlchemy async, asyncpg, Alembic |
| Authentication | Auth-v2, PyJWT, Argon2id password hashing, CSRF-protected refresh cookies |
| Queue modeling | scikit-learn, joblib, versioned local artifacts |
| Images and messaging | Optional ImageKit, SMTP, VAPID Web Push, and FCM |
| Local development | Docker Compose, Vite, Nginx |
| Automation | GitHub Actions, pytest, Vitest, ESLint, Playwright |

## API overview

The API prefix defaults to `/api/v1`. Interactive OpenAPI documentation is
available at `/docs` when the API is running. The table lists primary
PostgreSQL/Auth-v2 route groups; use OpenAPI for request schemas, filters,
response fields, and the complete route list.

| Resource | Route examples (suffixes under `/api/v1`) | Typical access |
|---|---|---|
| Health | `GET /health`, `GET /ready` | Public operational checks |
| Authentication | `/auth-v2/register`, `/login`, `/refresh`, `/logout`, `/logout-all`, `/profile`, `/sessions`, `/password-reset/*` | Public auth actions, then authenticated user/session |
| Campus management | `/auth-v2/campuses`, `/members`, `/{campus_id}/members/{user_id}` | Authenticated reads; administrative member and assignment operations |
| Queues | `/auth-v2/queues`, `/my-entries`, `/{queue_id}/entries`, `/{queue_id}/status` | Authenticated campus reads; students join; staff/admin manage |
| Announcements | `/auth-v2/announcements` and `/{announcement_id}` | Campus-scoped reads; authorized faculty/staff/admin create and manage |
| Events | `/auth-v2/events`, `/{event_id}/register`, `/{event_id}/attendees` | Published-event reads and user registration; authorized campus roles manage |
| Lost & Found | `/auth-v2/lost-found/reports`, `/claims`, `/images` | Authenticated, campus-scoped reports; owner and staff/admin actions |
| Notifications | `/auth-v2/notifications`, `/preferences`, `/devices` | Per-user access; staff/admin notification creation |

All resource paths above are relative to `/api/v1`. Health is a liveness check;
readiness checks PostgreSQL in production (or when enabled locally). The
unauthenticated metrics endpoint is process-local and should be restricted at
the network boundary before external exposure.

## Repository layout

```text
.
├── .github/workflows/       Backend, frontend, and compatibility CI
├── backend/
│   ├── app/api/v1/          Auth-v2, PostgreSQL features, health and routing
│   ├── app/core/            Settings, security, CORS, logging and limits
│   ├── app/database/        Async PostgreSQL and retained migration adapters
│   ├── app/models/          SQLAlchemy entities
│   ├── app/modules/         Auth, campus, queue and Lost & Found services
│   ├── app/workers/         Notification outbox worker
│   ├── alembic/versions/    PostgreSQL schema migrations
│   ├── scripts/             Backup, restore and migration utilities
│   └── tests/               Backend, integration and safety tests
├── docs/                    Development, API, auth, database, notifications
├── frontend/
│   ├── public/              Static assets and service worker resources
│   ├── src/                 React app, pages, context and API services
│   └── scripts/             Isolated Playwright E2E runner
├── compose.yaml             Local PostgreSQL, API, frontend, optional worker
├── render.yaml              Render API and optional worker service definitions
└── frontend/vercel.json     Vite build and API rewrite configuration
```

## Local setup

### Prerequisites

- Windows PowerShell examples below; adapt for other operating systems.
- Python 3.12, Node.js 24.12 or newer, and npm.
- Docker Desktop for the PostgreSQL service below, or a local PostgreSQL 16
  server.
- Git.

Firebase credentials are not required for the PostgreSQL API, Auth-v2, or
in-app notifications. SMTP is only needed to deliver password-reset email.

### Start PostgreSQL and the backend

From the repository root:

```powershell
if (-not (Test-Path backend\.env)) {
    Copy-Item backend\.env.example backend\.env
}
docker compose up -d postgres
```

Edit the newly created `backend\.env` for local use. Generate three distinct
random Auth-v2 secrets using a trusted local secret generator and keep them in
this ignored file. For a backend running on the host against the Compose
database, set `DATABASE_URL` to the async PostgreSQL URL for
`127.0.0.1:5434/campusloop_dev`, using your local database credentials. Do not
use local example credentials outside disposable development.

Then create the environment, install dependencies, apply local migrations, and
start the API:

```powershell
Set-Location backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic -c alembic.ini upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Do not run the migration command against a production database as part of local
setup.

### Start the frontend

In a second PowerShell terminal from the repository root:

```powershell
if (-not (Test-Path frontend\.env)) {
    Copy-Item frontend\.env.example frontend\.env
}
Set-Location frontend
npm ci
npm run dev
```

Open the Vite URL (normally `http://localhost:5173`). The Vite configuration
proxies `/api` to the local API. The API and interactive docs are available at
`http://127.0.0.1:8000` and `http://127.0.0.1:8000/docs`.

The default public API base is `/api/v1`. If you change ports or origins,
update the local API URL/proxy and `CORS_ORIGINS` together.

### Optional all-container stack

After creating and safely configuring `backend/.env`, run from the repository
root:

```powershell
docker compose up --build -d
```

Compose binds local services to loopback and uses named volumes for PostgreSQL
and ML artifacts. The API container connects to the Compose service hostname;
the host-run URL/port above is different. Review `compose.yaml` before changing
ports, environment injection, or volumes. Stopping containers should not
require deleting volumes.

## Configuration

Start with [`backend/.env.example`](./backend/.env.example) and
[`frontend/.env.example`](./frontend/.env.example). These templates are
configuration references, not production credentials. `.env` files belong in
local ignored files or a hosting provider's secret manager.

### Backend environment variable inventory

The following variables are defined by the backend settings/example. Defaults
are suitable only for their documented local or optional use.

| Variable(s) | Purpose |
|---|---|
| `APP_NAME`, `APP_ENV`, `APP_COMPONENT`, `DEBUG`, `API_V1_PREFIX`, `LOG_LEVEL` | Runtime identity, environment (`development`, `testing`, `production`), API/worker process, debug mode, route prefix, and logging. |
| `FRONTEND_URL`, `CORS_ORIGINS`, `CORS_PREVIEW_ORIGINS` | Frontend URL and exact allowed browser origins. Production origins must be HTTPS; do not use wildcard origins with credentials. |
| `DATABASE_URL`, `DEVELOPMENT_DATABASE_URL`, `TEST_DATABASE_URL`, `POSTGRES_READY_CHECK_ENABLED` | PostgreSQL URLs and readiness behavior. `DATABASE_URL` takes precedence; otherwise development/testing selects its respective URL. |
| `AUTH_V2_ENABLED`, `AUTH_V2_ACCESS_TOKEN_SECRET`, `AUTH_V2_REFRESH_TOKEN_SECRET`, `AUTH_V2_PASSWORD_RESET_SECRET` | Auth-v2 toggle and three distinct signing secrets. Production requires Auth-v2 and secrets of at least 32 characters. |
| `AUTH_V2_ACCESS_TOKEN_MINUTES`, `AUTH_V2_REFRESH_TOKEN_DAYS`, `AUTH_V2_PASSWORD_RESET_MINUTES`, `AUTH_V2_ISSUER`, `AUTH_V2_AUDIENCE` | Token lifetime and validation settings. |
| `AUTH_V2_COOKIE_NAME`, `AUTH_V2_CSRF_COOKIE_NAME`, `AUTH_V2_COOKIE_SECURE`, `AUTH_V2_COOKIE_SAMESITE` | Refresh/CSRF cookie names and browser security attributes. Production requires Secure cookies; `SameSite=None` also requires Secure. |
| `MIGRATION_MODE`, `MIGRATION_FEATURES`, `FIREBASE_COMPATIBILITY_ROUTES_ENABLED` | Migration configuration and retained legacy route gate. Production requires PostgreSQL mode and rejects Firebase compatibility routes. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_SSL`, `SMTP_STARTTLS` | Password-reset email. Production requires SMTP host, sender, and TLS; username/password must be supplied together if used. |
| `RATE_LIMIT_ENABLED`, `RATE_LIMIT_AUTH_REQUESTS`, `RATE_LIMIT_AUTH_WINDOW_SECONDS`, `RATE_LIMIT_QUEUE_WRITE_REQUESTS`, `RATE_LIMIT_QUEUE_WRITE_WINDOW_SECONDS`, `RATE_LIMIT_UPLOAD_REQUESTS`, `RATE_LIMIT_UPLOAD_WINDOW_SECONDS`, `RATE_LIMIT_WRITE_REQUESTS`, `RATE_LIMIT_WRITE_WINDOW_SECONDS`, `RATE_LIMIT_MAX_TRACKED_KEYS` | In-memory request limits. Counts reset at restart and are not shared across API instances. |
| `NOTIFICATION_OUTBOX_MAX_ATTEMPTS`, `NOTIFICATION_OUTBOX_BATCH_SIZE`, `NOTIFICATION_OUTBOX_BASE_BACKOFF_SECONDS`, `NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS`, `NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS`, `NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS` | Worker batch, retry/backoff, stale-claim, and polling behavior. |
| `WEB_PUSH_ENABLED`, `WEB_PUSH_PUBLIC_KEY`, `WEB_PUSH_PRIVATE_KEY`, `WEB_PUSH_SUBJECT`, `WEB_PUSH_TIMEOUT_SECONDS` | Optional VAPID Web Push. The public key may be exposed to the browser; the private key is worker-side secret material. |
| `DEVICE_SUBSCRIPTION_ENCRYPTION_KEY`, `FCM_DEVICE_TOKEN_ENCRYPTION_KEY` | Encryption for stored device subscriptions/tokens and compatibility with previously encrypted FCM tokens. Keep the active encryption key stable while rows depend on it. |
| `FCM_ENABLED`, `FIREBASE_PROJECT_ID`, `GOOGLE_APPLICATION_CREDENTIALS` | Optional FCM provider and Firebase Admin configuration. Not required by the core PostgreSQL API. |
| `USE_FIREBASE_EMULATORS`, `FIRESTORE_EMULATOR_HOST`, `FIREBASE_AUTH_EMULATOR_HOST` | Local/test emulator controls; never enable emulator hosts in production. |
| `IMAGEKIT_PUBLIC_KEY`, `IMAGEKIT_PRIVATE_KEY`, `IMAGEKIT_URL_ENDPOINT`, `IMAGEKIT_SIGNED_URL_EXPIRY_SECONDS` | Optional private Lost & Found image storage and signed URL settings. Keep the private key on the server only. |
| `ML_ARTIFACTS_DIR` | Writable directory for versioned queue model artifacts. It is local filesystem storage, not shared cloud storage. |

For production, also follow the checked-in [`render.yaml`](./render.yaml) and
[`backend/DEPLOYMENT.md`](./backend/DEPLOYMENT.md) requirements. Set
`APP_ENV=production`, `DEBUG=false`, `MIGRATION_MODE=postgres`,
`AUTH_V2_ENABLED=true`, the production database URL, three distinct signing
secrets, Secure cookies, an HTTPS `FRONTEND_URL`, exact HTTPS CORS origins, and
SMTP with TLS. Provider-specific settings are needed only when enabling that
provider. Never put secrets in frontend variables or source control.

Example shape only; replace every placeholder in the hosting provider's
protected settings. The example contains no reusable credentials:

```dotenv
APP_ENV=production
APP_COMPONENT=api
DATABASE_URL=<MANAGED_POSTGRESQL_URL>
AUTH_V2_ENABLED=true
AUTH_V2_ACCESS_TOKEN_SECRET=<DISTINCT_RANDOM_SECRET_1>
AUTH_V2_REFRESH_TOKEN_SECRET=<DISTINCT_RANDOM_SECRET_2>
AUTH_V2_PASSWORD_RESET_SECRET=<DISTINCT_RANDOM_SECRET_3>
AUTH_V2_COOKIE_SECURE=true
AUTH_V2_COOKIE_SAMESITE=none
FRONTEND_URL=https://<VERCEL_HOSTNAME>
CORS_ORIGINS=["https://<VERCEL_HOSTNAME>"]
SMTP_HOST=<SMTP_HOSTNAME>
SMTP_FROM_EMAIL=<VERIFIED_SENDER_ADDRESS>
SMTP_STARTTLS=true
```

### Frontend variables

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | API prefix; use `/api/v1` for Vite/Vercel proxy routing. |
| `VITE_WEB_PUSH_PUBLIC_KEY` | Optional public VAPID key compiled into the browser bundle. |

```dotenv
VITE_API_BASE_URL=/api/v1
VITE_WEB_PUSH_PUBLIC_KEY=<PUBLIC_VAPID_KEY_IF_ENABLED>
```

All `VITE_*` values are public build-time values. Do not put SMTP passwords,
private VAPID keys, Firebase service-account credentials, database URLs, or
ImageKit private keys in them.

## Security and data boundaries

- Passwords use Argon2id. Refresh tokens are rotated, hashed in storage, tied to
  active sessions, and revocable; logout and logout-all invalidate sessions.
- Refresh-cookie operations use CSRF protection. Production requires secure
  cookies and HTTPS origins. The frontend proxy avoids relying on direct
  browser requests across the separate Vercel and Render sites, where
  third-party-cookie restrictions may apply.
- API authorization checks role, campus scope, and resource ownership in the
  backend. Admin account/campus operations are not made public.
- PostgreSQL is the source of truth for active Auth-v2 and feature APIs.
  Firebase compatibility and migration code remain in the repository but are
  gated and are not part of the production API route set.
- Provider tests that mock SMTP, ImageKit, Web Push, or FCM do not prove live
  provider behavior. A provider accepting a push request is not proof that a
  device displayed it.
- The in-memory rate limiter and metrics are process-local. They are not
  distributed controls or shared observability for a multi-instance service.

## Testing and CI

Backend, from `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Frontend, from `frontend`:

```powershell
npm ci
npm test
npm run lint
npm run build
```

The backend GitHub Actions workflow provisions PostgreSQL 16, applies Alembic
migrations to its CI database, and runs backend tests. PostgreSQL-specific test
groups are explicitly enabled in CI. The frontend workflow runs Vitest, ESLint,
and a production build; a separate Playwright job uses an explicitly gated,
isolated disposable database. A separate Firebase emulator job tests retained
compatibility code in a demo project. Do not point test commands or seed scripts
at production or a shared database.

To run database-backed tests locally, provision a disposable PostgreSQL
database, set `APP_ENV=testing` and `TEST_DATABASE_URL` to that database, apply
the repository migrations, and enable only the needed opt-in test flags
(`RUN_POSTGRES_MODEL_TESTS=1` and/or `RUN_AUTH_V2_TESTS=1`). The Playwright
runner has its own disposable-database opt-in; see
[`frontend/scripts/run-playwright-e2e.mjs`](./frontend/scripts/run-playwright-e2e.mjs)
and the CI workflow. Do not run destructive integration tests against valuable
data.

No test suite or live provider check was run solely to produce this README.
Consult CI job results for a particular commit; mocked integration coverage
must not be described as a live provider verification.

## Deployment and operations

### Render API and worker

The checked-in Render manifest defines:

- An API service that installs `backend/requirements.txt`, runs Uvicorn, and
  checks `/api/v1/ready`.
- A separate optional notification worker running
  `python -m app.workers.notification_outbox_worker`.

The API start command does **not** run Alembic migrations. Apply reviewed
migrations through an authorized release procedure before routing traffic to
code that requires the new schema. The repository currently has migration
revision `20261231_0010`; check the Alembic head in the exact source revision
being released. Never run upgrades or downgrades against production as part of
local setup or this README.

The worker shares the production database and subscription-encryption key with
the API. For Web Push it also needs the VAPID private key and subject. Configure
provider secrets only in protected service settings. The Render manifest is
configuration evidence, not proof that dashboard variables, PostgreSQL
availability, worker health, or live delivery are correct.

### Vercel frontend

`frontend/vercel.json` builds the Vite app into `dist` and rewrites
`/api/v1/*` to the Render API. Keep `VITE_API_BASE_URL=/api/v1`; verify the
rewrite target and API origin when changing deployment domains. Browser
requests should use this same-origin path for refresh-cookie compatibility.

### Docker and schema operations

Root `compose.yaml` is for local development: it defines PostgreSQL 16, API,
frontend, persistent local volumes, health checks, and an opt-in worker
profile. It is not a production deployment specification. PostgreSQL backups
and restores have dedicated utilities under `backend/scripts/`; review their
documentation and target safeguards before using them. No backup, restore,
migration, or deployment is performed by these README instructions.

### Health and observability

- `GET /api/v1/health` is a liveness check for the API process.
- `GET /api/v1/ready` checks PostgreSQL in production or when the readiness
  check is enabled locally.
- `GET /api/v1/metrics` exposes aggregate process-local counters; restrict it
  at the network boundary before exposing it beyond a trusted environment.
- Structured logs include generated request IDs. Worker delivery status
  describes provider acceptance, not confirmed end-user receipt.

No deployment workflow is defined in this repository. Provider-side automatic
deployment settings and the state of any live deployment are outside the
repository and have not been verified here.

## Current limitations and possible next steps

These are implementation boundaries, not promises of a release schedule:

1. Replace or complement process-local rate limiting and metrics before scaling
   the API across multiple instances.
2. Provide a PostgreSQL-backed queue-model training workflow if training from
   current application records is required; the existing compatibility
   training route reads Firestore.
3. Decide on durable/shared model artifact storage before multi-instance model
   serving; the current registry uses a local filesystem.
4. Configure and exercise real SMTP, ImageKit, Web Push, or FCM test resources
   separately from mocked tests.
5. Add genuine product screenshots and keep API/configuration documentation
   synchronized with code and release workflows.

## Documentation

- [Development guide](./docs/DEVELOPMENT.md)
- [API reference](./docs/API_REFERENCE.md)
- [Authentication](./docs/AUTHENTICATION.md)
- [Database and migrations](./docs/DATABASE.md)
- [Notifications](./docs/NOTIFICATIONS.md)
- [Backend deployment configuration](./backend/DEPLOYMENT.md)
- [Optional FCM configuration](./docs/FCM_CONFIGURATION.md)
- [Production readiness tracking](./PRODUCTION_READINESS.md) — historical
  audit/checkpoint notes; verify details against current code and CI before
  treating them as current deployment status.

## License and author

Licensed under the [Apache License 2.0](./LICENSE).

**Author:** [Aditya Shukla](https://github.com/adityashukla15)
