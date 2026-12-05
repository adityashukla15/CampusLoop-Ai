# CampusLoop AI Frontend

React/Vite frontend for the FastAPI + Firebase backend.

## Setup

```powershell
Copy-Item .env.example .env
npm install
npm run dev
```

Set `VITE_API_BASE_URL` to the FastAPI `/api/v1` URL and provide the Firebase Web SDK client configuration variables from the approved Firebase project.

## Commands

```powershell
npm run lint
npm run test
npm run build
npm run preview
```

See `../FRONTEND_INTEGRATION.md` for endpoint and authentication integration details.
