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
that platform. The application does not currently include a container image,
hosting-provider manifest, or automatic deployment workflow.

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
overridden when needed.

ImageKit variables (`IMAGEKIT_PUBLIC_KEY`, `IMAGEKIT_PRIVATE_KEY`, and
`IMAGEKIT_URL_ENDPOINT`) are needed only for ImageKit-backed image operations.
Store the private key in the hosting platform's secret manager. The Firebase
Auth and Firestore APIs require network access to the configured Firebase
project; push delivery uses Firebase Cloud Messaging. Do not enable emulator
settings in production.

## Firestore indexes

Review the query index manifest before applying it to the intended project.
Deployment is explicit and must be performed by an authorized operator:

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
firebase deploy --only firestore:indexes --project <approved-firebase-project-id>
```

This repository does not deploy indexes automatically. Do not use a production
project ID for local emulator tests.

## Health endpoints

- `GET /api/v1/health` is a liveness check. It confirms the API process is
  serving and does not depend on Firebase.
- `GET /api/v1/ready` checks Firestore with a bounded, read-only query. It
  returns a non-success status when Firestore is unavailable and does not
  return credentials or connection details.

Monitoring systems should use liveness to detect process availability and
readiness to decide whether the instance should receive traffic.

## CI and verification status

`.github/workflows/backend-ci.yml` runs compilation and the normal backend test
suite on pull requests and pushes to `main`. Those tests do not require
production Firebase credentials. A separate CI job starts Firestore Emulator
with the dedicated `demo-campusloop-emulator` project and runs only the
opt-in emulator integration tests.

The local normal test suite and compile checks have been run in this
worktree. Firestore Emulator execution was not available locally because the
Firebase CLI and Java were absent. GitHub Actions has not run this workflow
unless a corresponding workflow run is reported separately. No production
deployment or production Firebase resource change is implied by these checks.

## Operational limitation

Notification outbox retry processing is an ADMIN-authorized bounded API
operation. No scheduler is included; an operator must arrange periodic
invocation through an approved, authenticated process for automatic retries.
