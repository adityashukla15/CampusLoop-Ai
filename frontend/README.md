# CampusLoop AI Frontend

React/Vite frontend for the FastAPI + PostgreSQL backend.

## Setup

```powershell
Copy-Item .env.example .env
npm ci
npm run dev
```

Set `VITE_API_BASE_URL` to `/api/v1`. The Vite development proxy forwards that
path to the local API, and `vercel.json` forwards it to Render in production,
keeping refresh and CSRF cookies first-party to the browser. The client
appends `/api/v1` when it is not already present. Vite reads these values at
startup/build time; restart Vite after changing `.env`. Push notifications
are optional.
To enable browser push, set the public `VITE_WEB_PUSH_PUBLIC_KEY` VAPID value
and configure the API and separate worker. The browser requests permission
only after the user chooses to enable push. Never put a VAPID private key,
Firebase Admin credentials, or other server secrets in frontend configuration.

## Commands

```powershell
npm run lint
npm run test
npm run build
npm run preview
```

## Playwright E2E

The E2E runner creates a uniquely named PostgreSQL database for each run,
applies Alembic migrations, and provisions synthetic campus, admin, faculty,
staff, and student records. It generates account passwords and Auth-v2 signing
keys at runtime, verifies each role through `/api/v1/auth-v2/login`, then
removes only the database it created. Passwords and signing keys are not
printed or written to the repository.

Point the runner at a **loopback-only disposable PostgreSQL server** whose
maintenance database is `postgres`. Both settings below are mandatory; the
runner refuses remote hosts, existing database names, or missing opt-in:

```powershell
$env:CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE = '1'
$env:CAMPUS_E2E_ADMIN_DATABASE_URL = 'postgresql+asyncpg://postgres@127.0.0.1:55432/postgres'
npm run test:e2e
Remove-Item Env:CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE
Remove-Item Env:CAMPUS_E2E_ADMIN_DATABASE_URL
```

Use the connection string for a local disposable PostgreSQL instance only.
Do not point it at a shared, development, staging, or production server. The
Web Push delivery test stays disabled by this runner; these E2E tests do not
send external notifications.

See `../FRONTEND_INTEGRATION.md` for endpoint and authentication integration
details and `../docs/DEVELOPMENT.md` for the full local setup, environment
configuration, API overview, and troubleshooting guide.
