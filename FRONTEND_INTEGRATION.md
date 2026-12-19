# CampusLoop Frontend Integration

## Architecture

- React 19 + Vite
- Firebase Authentication client SDK
- FastAPI application data API through Axios
- TanStack Query for server state
- React Hook Form + Zod for validated forms
- Tailwind CSS, Lucide React, Framer Motion, Recharts
- Protected and role-aware React routes

## Authentication

Firebase creates and restores browser sessions. Every application API request obtains the current Firebase ID token and sends it as `Authorization: Bearer <token>`.

After signup or sign-in, the frontend calls `POST /api/v1/auth/profile/sync`. The backend creates a STUDENT profile when missing and does not allow the frontend to assign privileged roles. The frontend then loads `GET /api/v1/auth/profile` as part of profile synchronization.

## API mapping

| Feature | Endpoint | Method | Authentication |
| --- | --- | --- | --- |
| Verify token | `/auth/verify` | POST | Firebase bearer token |
| Sync profile | `/auth/profile/sync` | POST | Firebase bearer token |
| Get/update profile | `/auth/profile` | GET/PUT | Active profile |
| Admin user listing/detail/update | `/admin/users`, `/admin/users/{uid}` | GET/PATCH | ADMIN |
| Campuses | `/campuses`, `/campuses/{campus_id}` | GET/POST/PATCH | Active profile; mutations are role-restricted |
| Campus assignment | `/campuses/{campus_id}/members/{uid}` | PUT | ADMIN |
| Queues | `/queues` | GET/POST/PATCH | Active profile; mutations by role |
| Join queue | `/queues/{queue_id}/entries` | POST | STUDENT; UID and campus derived from verified profile |
| My queue entries | `/queues/my-entries` | GET | STUDENT |
| Cancel queue entry | `/queues/entries/{entry_id}/cancel` | PATCH | STUDENT |
| Serve/complete entry | `/queues/entries/{entry_id}/serve`, `/complete` | PATCH | STAFF or ADMIN |
| Queue status/prediction | `/queues/{queue_id}/status` | GET | Active profile |
| Queue analytics | `/queues/{queue_id}/analytics` | GET | Active profile |
| Queue insights | `/queues/{queue_id}/insights`, `/insights/campus` | GET | Active profile |
| Pause queue | `/queues/{queue_id}/pause?is_paused=` | PATCH | STAFF or ADMIN |
| Queue alerts/model training | `/queues/{queue_id}/alerts/evaluate`, `/train-model` | POST | Role-restricted |
| Lost/found reports | `/lost-found/reports` | GET/POST | Active profile |
| Report update/close | `/lost-found/reports/{id}` | PATCH/DELETE | Owner or authorized role |
| Report images | `/lost-found/reports/{report_id}/images`, `/lost-found/reports/{report_id}/images/{image_id}` | GET/POST/DELETE | Active profile; owner/STAFF/ADMIN for mutation |
| Match suggestions | `/lost-found/reports/{id}/matches` | GET | Active profile |
| Claims | `/lost-found/reports/{id}/claims` | GET/POST | Active profile |
| Review/cancel claim | `/lost-found/claims/{claim_id}/review`, `/cancel` | PATCH/POST | Role and ownership rules |
| Announcements | `/announcements` | GET/POST | Active profile; create by allowed managers |
| Announcement update/publish/archive | `/announcements/{id}` and subroutes | PATCH/POST | FACULTY, STAFF, or ADMIN according to ownership |
| Events | `/events` | GET/POST | Active profile; create by managers |
| Event mutation/publish/cancel | `/events/{id}` subroutes | PATCH/POST | FACULTY, STAFF, or ADMIN |
| Event registration | `/events/{id}/register` | POST/DELETE/GET | Active profile |
| Event reconciliation | `/events/{id}/reconcile-registration-count` | POST | ADMIN |
| Notifications | `/notifications` | GET | Active profile |
| Read notifications | `/notifications/{id}/read`, `/notifications/read-all` | PATCH | Active profile |
| Device registration | `/notifications/devices` | GET/POST/DELETE | Active profile |
| Notification preferences | `/notifications/preferences` | GET/PATCH | Active profile |
| Outbox retry batch | `/notifications/admin/outbox/process` | POST | ADMIN |
| Health | `/health` | GET | Public |
| Readiness | `/ready` | GET | Public |
| Aggregate metrics | `/metrics` | GET | Public; local/demo use, restrict at the network boundary |

Paths in the table are relative to the configured API base URL, normally
`http://127.0.0.1:8000/api/v1`. The live OpenAPI document at `/openapi.json`
and Swagger UI at `/docs` are the source of truth for request/response schemas.

## Current boundaries

- Queue joining is implemented at `POST /queues/{queue_id}/entries`; the
  backend derives the user and campus from the verified active profile.
- Admin user list/detail/update routes are implemented under `/admin/users`
  and require ADMIN authorization.
- Browser Web Push is not implemented. The notifications UI can manage server
  preferences and registered devices, but no VAPID token acquisition or
  browser service-worker delivery is enabled.

## Environment

Create `frontend/.env` from `.env.example`:

- `VITE_API_BASE_URL`: `/api/v1` for same-origin hosting or the HTTPS FastAPI `/api/v1` URL for separate hosting.
- Firebase web configuration variables: API key, auth domain, project ID, storage bucket, messaging sender ID, and app ID.

These Firebase values are client configuration, not Admin credentials or
secrets. Vite embeds `VITE_*` values into the browser build; never put Firebase
service-account credentials or the ImageKit private key in this file.

## Local run

Run these in separate terminals from the repository root.

Backend:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Frontend:

```powershell
Set-Location .\frontend
npm ci
npm run dev
```

Development CORS allows only `http://localhost:5173` and `http://127.0.0.1:5173`. Cookie credentials are disabled because the client sends Firebase ID tokens in the Authorization header. Production CORS must remain an exact HTTPS origin list in `CORS_ORIGINS`.

## Verification

Run:

```powershell
npm run lint
npm run test
npm run build
```
