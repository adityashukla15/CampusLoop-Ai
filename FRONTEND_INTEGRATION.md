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
| Campuses | `/campuses` | GET/POST/PATCH/PUT | Active profile; mutations ADMIN |
| Queues | `/queues` | GET/POST/PATCH | Active profile; mutations by role |
| My queue entries | `/queues/my-entries` | GET | STUDENT |
| Cancel queue entry | `/queues/entries/{entry_id}/cancel` | PATCH | STUDENT |
| Serve/complete entry | `/queues/entries/{entry_id}/serve`, `/complete` | PATCH | STAFF or ADMIN |
| Queue status/prediction | `/queues/{queue_id}/status` | GET | Active profile |
| Queue analytics | `/queues/{queue_id}/analytics` | GET | Active profile |
| Queue insights | `/queues/{queue_id}/insights`, `/insights/campus` | GET | Active profile |
| Pause queue | `/queues/{queue_id}/pause?is_paused=` | PATCH | STAFF or ADMIN |
| Lost/found reports | `/lost-found/reports` | GET/POST | Active profile |
| Report update/close | `/lost-found/reports/{id}` | PATCH/DELETE | Owner or authorized role |
| Report images | `/lost-found/reports/{id}/images` | GET/POST/DELETE | Active profile; owner/STAFF/ADMIN for mutation |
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

## Missing backend contracts

- Queue joining is missing from the FastAPI router. `app.modules.queues.entry_service.join_queue(queue_id, student_uid, student_campus_id)` exists and returns the existing `QueueEntryResponse` shape. The required route can be `POST /queues/{queue_id}/entries`, with `require_roles(UserRole.STUDENT)`, no client-supplied UID/campus ID, deriving both from the active verified profile, and returning 201. Map missing queue/campus mismatch to 404/403 and inactive, paused, duplicate-active, or capacity conditions to 409. This is a new public contract; no frontend success is simulated.
- User/role administration is missing from both the FastAPI router and auth service/schema layer. A secure proposal is `GET /admin/users` with bounded pagination and role/status filters, plus `PATCH /admin/users/{uid}/role` using a new strict `RoleUpdateRequest` schema and a paged admin-user response schema. Require `UserRole.ADMIN`, validate target role against the existing `UserRole` enum, prevent unauthorized privilege escalation, scope and audit all changes, and never accept role changes from signup/profile-update endpoints. Implementing this would add backend service, schema, route, authorization tests, and an audit policy; it has not been implemented.
- Web Push browser setup has no public FCM browser configuration or public VAPID-key contract, so browser FCM registration is not invented. Existing device-token registration endpoints remain available through backend/device integration only.

## Environment

Create `frontend/.env` from `.env.example`:

- `VITE_API_BASE_URL`: FastAPI `/api/v1` URL.
- Firebase web configuration variables: API key, auth domain, project ID, storage bucket, messaging sender ID, and app ID.

These Firebase values are client configuration, not Admin credentials or secrets.

## Local run

```powershell
cd backend
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

cd ../frontend
npm install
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
