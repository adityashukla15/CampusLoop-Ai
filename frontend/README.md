# CampusLoop AI Frontend

React/Vite frontend for the FastAPI + Firebase backend.

## Setup

```powershell
Copy-Item .env.example .env
npm ci
npm run dev
```

Set `VITE_API_BASE_URL` to `/api/v1` for same-origin hosting or to the HTTPS FastAPI `/api/v1` URL for separate hosting. Provide the Firebase Web SDK client configuration variables from the approved Firebase project.

## Commands

```powershell
npm run lint
npm run test
npm run build
npm run preview
```

See `../FRONTEND_INTEGRATION.md` for endpoint and authentication integration
details and `../docs/DEVELOPMENT.md` for the full local setup, environment
configuration, API overview, and troubleshooting guide.
