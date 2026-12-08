# CampusLoop AI

CampusLoop AI is a campus-services application for managing student queues,
events, announcements, and lost-and-found reports. It includes role-aware
access, queue wait estimates, notification preferences, and an asynchronous
notification outbox.

## Stack and architecture

- **Frontend:** React 19, Vite, Firebase Authentication, Axios, and TanStack
  Query.
- **API:** FastAPI verifies Firebase ID tokens, applies role/campus
  authorization, and serves the versioned `/api/v1` REST API.
- **Data:** Firestore is accessed by the backend Firebase Admin SDK.
  Firestore Security Rules deny direct client access by default.
- **Images:** Private Lost & Found files use ImageKit and short-lived signed
  URLs when configured.
- **Notifications:** In-app notification records and push jobs are persisted
  in Firestore. A separate worker processes the outbox and can send through
  Firebase Cloud Messaging (FCM).
- **Queue estimates:** Approved ML artifacts are versioned on local storage;
  baseline predictions remain available as fallback.
- **Operations:** Local liveness/readiness checks, request IDs, structured
  logs, process-local metrics, and in-memory API rate limiting are included.

## Quick start (Windows PowerShell)

Prerequisites: Python 3.12, Node.js 24.12 or newer, and npm. Firebase project
credentials are needed for Firebase-backed application features; the API
health endpoint can run without them.

1. Configure the backend:

   ```powershell
   if (-not (Test-Path backend\.env)) {
       Copy-Item backend\.env.example backend\.env
   }
   Set-Location backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   Edit `backend\.env` locally. Set the approved Firebase project and
   credentials as needed. Never put Admin credentials in frontend settings.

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

   Set the Firebase **web client** values in `frontend\.env`. They are public
   browser configuration; do not put service-account keys, ImageKit private
   keys, or other server secrets in any `VITE_*` variable.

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

Firebase Auth and Firestore Emulator integration tests are opt-in and use the
isolated `demo-campusloop-emulator` project. Follow the guarded instructions
in [backend/FIRESTORE_INDEXES.md](./backend/FIRESTORE_INDEXES.md); do not point
automated tests at a production Firebase project.

## Project status and limitations

Read [PRODUCTION_READINESS.md](./PRODUCTION_READINESS.md) for phase status and
verification results. This repository does not automatically deploy the
frontend, API, worker, Firestore rules, or indexes. The in-memory rate limiter
and process-local metrics are single-instance/local-demo features. Browser
push setup is not implemented; FCM provider acceptance is not proof of device
delivery.
