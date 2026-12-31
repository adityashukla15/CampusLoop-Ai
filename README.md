# CampusLoop AI

CampusLoop AI is a campus-services application for managing student queues,
events, announcements, and lost-and-found reports. It includes role-aware
access, queue wait estimates, notification preferences, and an asynchronous
notification outbox.

## Stack and architecture

- **Frontend:** React 19, Vite, Auth-v2, Axios, and TanStack Query.
- **API:** FastAPI provides PostgreSQL-backed authentication and
  role/campus authorization through the versioned `/api/v1` REST API.
- **Data:** PostgreSQL is the source of truth for application accounts,
  campuses, queues, Lost & Found, events, announcements, and in-app
  notifications.
- **Images:** Private Lost & Found files use ImageKit and short-lived signed
  URLs when configured.
- **Notifications:** PostgreSQL stores in-app notifications, preferences,
  subscriptions, and delivery state. Standard Web Push uses VAPID through
  provider adapters; the separately runnable worker is independent of Firebase.
- **Queue estimates:** Approved ML artifacts are versioned on local storage;
  baseline predictions remain available as fallback.
- **Operations:** Local liveness/readiness checks, request IDs, structured
  logs, process-local metrics, and in-memory API rate limiting are included.

## Quick start (Windows PowerShell)

Prerequisites: Python 3.12, Node.js 24.12 or newer, npm, and PostgreSQL.
Firebase credentials are not required for core application or Web Push use.

1. Configure the backend:

   ```powershell
   if (-not (Test-Path backend\.env)) {
       Copy-Item backend\.env.example backend\.env
   }
   Set-Location backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   Edit `backend\.env` locally with the PostgreSQL URL and required Auth-v2 and
   SMTP settings. Web Push and FCM are disabled by default. Never put VAPID
   private keys or Firebase Admin credentials in frontend settings.

2. Start the API in this terminal:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

3. Configure and start the frontend in a second terminal:

   ```powershell
   Set-Location (git rev-parse --show-toplevel)
   if (-not (Test-Path frontend\.env)) {
       Copy-Item frontend\.env.example frontend\.env
   }
   Set-Location frontend
   npm ci
   npm run dev
   ```

   The optional `VITE_WEB_PUSH_PUBLIC_KEY` can be added to `frontend\.env`.
   It is public; never put the VAPID private key, service-account keys, ImageKit
   private keys, or other server secrets in any `VITE_*` variable.

4. Open the Vite URL shown in the terminal (normally
   `http://localhost:5173`). The API is at `http://127.0.0.1:8000`; its
   interactive documentation is `http://127.0.0.1:8000/docs`.

For detailed setup, configuration, API groups, testing, and troubleshooting,
see [docs/DEVELOPMENT.md](./docs/DEVELOPMENT.md). For optional local containers,
see [backend/DEPLOYMENT.md](./backend/DEPLOYMENT.md).

## Tests and checks

From `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

From `frontend`:

```powershell
npm test
npm run lint
npm run build
```

Legacy Firebase Auth and Firestore Emulator tests are opt-in and use the
isolated `demo-campusloop-emulator` project. They cover retained compatibility
paths, not the PostgreSQL core. Follow the guarded instructions in
[backend/FIRESTORE_INDEXES.md](./backend/FIRESTORE_INDEXES.md); do not point
automated tests at a production Firebase project.

## Project status and limitations

Read [PRODUCTION_READINESS.md](./PRODUCTION_READINESS.md) for phase status and
verification results. This repository does not automatically deploy the
frontend, API, or optional worker. The in-memory rate limiter and process-local
metrics are single-instance/local-demo features. Mocked provider tests do not
prove delivery to real browsers or devices.

Firebase Admin remains an optional FCM adapter dependency and supports
explicitly gated legacy compatibility and migration tooling. The browser uses
the standard Push API; core authentication, PostgreSQL features, and
notifications do not require Firebase. See
[docs/NOTIFICATIONS.md](./docs/NOTIFICATIONS.md) for provider setup and
[docs/FCM_CONFIGURATION.md](./docs/FCM_CONFIGURATION.md) for the optional FCM
adapter.
