# CampusLoop AI Architecture Audit

Audit date: 2026-12-25

## Scope and Safety

This document records the current repository state before the PostgreSQL and first-party authentication migration. It is based on source inspection, existing test inventory, configuration files, and deployment manifests. It does not claim live Firebase, Firestore, FCM, ImageKit, hosting, or end-to-end verification beyond existing test evidence.

No database migration, application data change, credential change, deployment, or external service call was performed for this audit.

## Repository Baseline

- Repository: `C:\Users\LENOVO\CampusLoop-Ai`
- Primary branch: `main`
- Worktree at audit time: no tracked changes; one untracked `backend/stitch_stocksync_loop_enterprise_platform.zip` archive existed.
- The branch is reported behind `origin/main` by one commit.

## Executive Summary

CampusLoop is a React/Vite frontend and FastAPI backend that currently uses Firebase Authentication and Firebase Admin/Firestore for primary application identity and data storage. The backend has no SQLAlchemy, Alembic, or PostgreSQL implementation. AI functionality exists locally in-process: queue wait-time prediction uses versioned scikit-learn artifacts, and Lost & Found matching uses TF-IDF/cosine similarity.

The migration has two main technical fronts:

1. Replace Firebase ID-token authentication and Firestore application persistence with first-party JWT sessions and PostgreSQL.
2. Replace the browser and backend API contracts progressively while preserving the current REST response patterns and existing ML behavior.

The work is substantial but manageable if completed feature by feature. The highest migration risks are authentication/session replacement, queue concurrency, notification outbox delivery, Lost & Found image ownership, and preserving existing Firestore data during the cutover.

## Backend Architecture

The backend uses a FastAPI application object in `backend/app/main.py`. Route modules are mounted below `settings.API_V1_PREFIX`, normally `/api/v1`, by `backend/app/api/router.py`.

Cross-cutting components include:

- Pydantic v2 request/response schemas by feature module.
- Firebase bearer-token verification in `backend/app/core/security.py`.
- Per-IP/per-user in-memory rate limiting in `backend/app/core/rate_limit.py`.
- Structured logging and request-observability middleware.
- Security headers and general request-size middleware.
- Centralized exception handlers and CORS configuration.
- Firestore-based services and transactions rather than a repository/database abstraction.
- Local ML services and a configurable local artifact directory.

The backend is currently modular by domain, but no maintainable SQL data layer, migration framework, or application-factory pattern exists.

## Complete Backend API Surface

The global prefix is `/api/v1`.

### Root and health

| Method | Path | Access | Purpose |
|---|---|---|---|
| GET | `/` | Public | API root information |
| GET | `/api/v1/health` | Public | Liveness |
| GET | `/api/v1/ready` | Public | Firestore readiness |
| GET | `/api/v1/metrics` | Public | Process aggregate metrics |

### Authentication and users

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/v1/auth/verify` | Firebase bearer token | Verify ID token |
| POST | `/api/v1/auth/profile/sync` | Firebase bearer token | Create/synchronize profile |
| GET | `/api/v1/auth/me` | Firebase bearer token | Current token/user view |
| GET | `/api/v1/auth/profile` | Active profile | Current profile |
| PUT | `/api/v1/auth/profile` | Active profile | Update protected-profile fields safely |
| GET | `/api/v1/admin/users` | ADMIN | List/search users |
| GET | `/api/v1/admin/users/{uid}` | ADMIN | User details |
| PATCH | `/api/v1/admin/users/{uid}` | ADMIN | Role/status/campus update |

### Campuses

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/v1/campuses` | ADMIN | Create campus |
| GET | `/api/v1/campuses` | Active profile | List campuses |
| GET | `/api/v1/campuses/{campus_id}` | Active profile | Campus details |
| PATCH | `/api/v1/campuses/{campus_id}` | ADMIN | Update campus |
| PUT | `/api/v1/campuses/{campus_id}/members/{uid}` | ADMIN | Assign/reassign campus member |

### Queues

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/v1/queues` | ADMIN/STAFF | Create queue |
| GET | `/api/v1/queues` | Active profile | List queues |
| GET | `/api/v1/queues/{queue_id}` | Active profile | Queue details |
| PATCH | `/api/v1/queues/{queue_id}` | ADMIN/STAFF | Update queue |
| PATCH | `/api/v1/queues/{queue_id}/pause` | ADMIN/STAFF | Pause/resume queue |
| POST | `/api/v1/queues/{queue_id}/reconcile-counters` | ADMIN | Dry-run/repair counters |
| POST | `/api/v1/queues/{queue_id}/entries` | STUDENT | Join queue |
| GET | `/api/v1/queues/my-entries` | STUDENT | Current/user entries |
| PATCH | `/api/v1/queues/entries/{entry_id}/cancel` | STUDENT/authorized role | Cancel entry |
| PATCH | `/api/v1/queues/entries/{entry_id}/serve` | ADMIN/STAFF | Serve entry |
| PATCH | `/api/v1/queues/entries/{entry_id}/complete` | ADMIN/STAFF | Complete entry |
| GET | `/api/v1/queues/{queue_id}/status` | Active profile | Queue status |
| GET | `/api/v1/queues/{queue_id}/analytics` | Active profile | Queue analytics |
| GET | `/api/v1/queues/{queue_id}/insights` | Active profile | Queue insights |
| GET | `/api/v1/queues/insights/campus` | Active profile | Campus insights |
| POST | `/api/v1/queues/{queue_id}/train-model` | ADMIN/STAFF | Train/update model |
| POST | `/api/v1/queues/{queue_id}/alerts/evaluate` | ADMIN/STAFF | Evaluate alerts |

### Lost & Found

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/v1/lost-found/reports` | Active profile | Create report |
| GET | `/api/v1/lost-found/reports` | Active profile | List/search reports |
| GET | `/api/v1/lost-found/reports/my-reports` | Active profile | Current user's reports |
| GET | `/api/v1/lost-found/reports/{report_id}` | Active profile | Report detail |
| PATCH | `/api/v1/lost-found/reports/{report_id}` | Owner/admin/staff | Update report |
| DELETE | `/api/v1/lost-found/reports/{report_id}` | Owner/admin/staff | Resolve/close report |
| POST | `/api/v1/lost-found/reports/{report_id}/images` | Owner/admin/staff | Upload private image |
| GET | `/api/v1/lost-found/reports/{report_id}/images` | Active profile | List signed image metadata |
| DELETE | `/api/v1/lost-found/reports/{report_id}/images/{image_id}` | Owner/admin/staff | Delete image |
| GET | `/api/v1/lost-found/reports/{report_id}/matches` | Active profile | Matching suggestions |
| POST | `/api/v1/lost-found/reports/{report_id}/claims` | Active profile | Submit claim |
| GET | `/api/v1/lost-found/reports/{report_id}/claims` | Owner/admin/staff | List claims |
| GET | `/api/v1/lost-found/claims/{claim_id}` | Active profile | Claim detail |
| PATCH | `/api/v1/lost-found/claims/{claim_id}/review` | Owner/admin/staff | Approve/reject claim |
| POST | `/api/v1/lost-found/claims/{claim_id}/cancel` | Claim owner/admin/staff | Cancel claim |

### Announcements

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/v1/announcements` | ADMIN/FACULTY/STAFF | Create announcement |
| GET | `/api/v1/announcements` | Active profile | List/filter announcements |
| GET | `/api/v1/announcements/{announcement_id}` | Active profile | Announcement detail |
| PATCH | `/api/v1/announcements/{announcement_id}` | ADMIN/FACULTY/STAFF | Update announcement |
| POST | `/api/v1/announcements/{announcement_id}/publish` | ADMIN/FACULTY/STAFF | Publish |
| POST | `/api/v1/announcements/{announcement_id}/archive` | ADMIN/FACULTY/STAFF | Archive |

### Events

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/v1/events` | ADMIN/FACULTY/STAFF | Create event |
| GET | `/api/v1/events` | Active profile | List/filter events |
| GET | `/api/v1/events/{event_id}` | Active profile | Event detail |
| PATCH | `/api/v1/events/{event_id}` | ADMIN/FACULTY/STAFF | Update event |
| POST | `/api/v1/events/{event_id}/publish` | ADMIN/FACULTY/STAFF | Publish |
| POST | `/api/v1/events/{event_id}/cancel` | ADMIN/FACULTY/STAFF | Cancel |
| POST | `/api/v1/events/{event_id}/complete` | ADMIN/FACULTY/STAFF | Complete |
| POST | `/api/v1/events/{event_id}/reconcile-registration-count` | ADMIN | Reconcile capacity count |
| POST | `/api/v1/events/{event_id}/register` | Active profile | Register |
| DELETE | `/api/v1/events/{event_id}/register` | Active profile | Cancel registration |
| GET | `/api/v1/events/{event_id}/registration` | Active profile | Current registration |
| GET | `/api/v1/events/{event_id}/attendees` | Organizer/admin/staff | Participant list |

### Notifications

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/api/v1/notifications/admin/outbox/process` | ADMIN | Process outbox batch |
| GET | `/api/v1/notifications` | Active profile | List notifications |
| GET | `/api/v1/notifications/unread-count` | Active profile | Unread count |
| PATCH | `/api/v1/notifications/read-all` | Active profile | Mark all read |
| PATCH | `/api/v1/notifications/{notification_id}/read` | Active profile | Mark read |
| POST | `/api/v1/notifications/devices` | Active profile | Register device |
| GET | `/api/v1/notifications/devices` | Active profile | List devices |
| DELETE | `/api/v1/notifications/devices/{device_id}` | Active profile | Remove device |
| GET | `/api/v1/notifications/preferences` | Active profile | Get preferences |
| PATCH | `/api/v1/notifications/preferences` | Active profile | Update preferences |

## Frontend Architecture

The frontend is React 19 with Vite and TanStack Query. [frontend/src/App.jsx](../frontend/src/App.jsx) declares these routes:

- `/` landing
- `/login`
- `/signup`
- `/dashboard`
- `/queues`
- `/lost-found`
- `/announcements`
- `/announcements/:announcementId`
- `/events`
- `/events/:eventId`
- `/notifications`
- `/profile`
- `/admin`
- `*` not found

All protected routes are nested below `ProtectedRoute`; `/admin` additionally requires the `ADMIN` role.

Frontend API calls are centralized in `frontend/src/services/services.js` and use a shared Axios client in `frontend/src/services/apiClient.js`. The current client obtains a Firebase ID token through `firebase/auth` and attaches it as `Authorization: Bearer <token>`.

Authentication state is currently Firebase-only in `frontend/src/context/AuthContext.jsx`. It restores sessions, signs up, signs in, signs out, resets passwords, and synchronizes the CampusLoop profile.

## Firebase and Firestore Dependencies

### Authentication dependencies

- Frontend Firebase Web SDK and browser persistence.
- Firebase `createUserWithEmailAndPassword`, `signInWithEmailAndPassword`, `onAuthStateChanged`, password reset, and ID-token retrieval.
- Backend Firebase Admin ID-token verification and account-disabled/revoked-token checks.
- Profile synchronization in every authenticated profile load.
- The backend uses UID as the primary identity key throughout application services.

### Firestore dependencies

Firestore is the primary application database. Key collections and subcollections include:

- `users`
- `campuses`
- `campus_codes`
- `campus_assignment_audit`
- `queues`
- `queue_entries`
- `queue_active_entries`
- `queue_counters`
- `lost_found_reports`
- `lost_found_claims`
- `lost_found_claim_audit`
- `lost_found_report_audit`
- `lost_found_matching_results`
- `announcements`
- `events`
- `events/{eventId}/registrations`
- `event_audit_logs`
- `notifications`
- `notification_preferences`
- `notification_deliveries`
- `notification_outbox`
- `user_devices`
- `notification_audit`

Firestore is accessed with the Firebase Admin SDK, document-ID cursors, server timestamps, transactions, and bounded reads. Composite indexes are declared in `backend/firestore.indexes.json`. The direct-client rules deny application writes and are not the primary authorization boundary.

### Optional external integrations

- FCM delivery is implemented behind the notification outbox and remains optional for core application operation.
- ImageKit private images and signed URLs are optional but integrated into Lost & Found.
- Browser push is not implemented: no VAPID acquisition, service worker, or web FCM token flow exists in the inspected frontend.
- Firebase Emulator and dedicated Firestore integration tests exist and are opt-in.

## Database and Persistence Audit

No SQLAlchemy 2.0, async PostgreSQL driver, Alembic, or PostgreSQL connection exists in the project dependencies or source. The application currently depends on Firebase Admin and Firestore for all primary application reads/writes.

There is no SQL migration/rollback mechanism. Firestore index and rules configuration are the only schema-like artifacts.

Critical existing concurrency mechanisms include:

- Firestore transactions for queue join/cancel/serve/complete operations.
- Campus assignment and audit transactions.
- Event registration and capacity transactions.
- Lost & Found claim/review transactions.
- Notification outbox transactional claims and stale recovery.
- Queue counter reconciliation with version guards.

These behaviors must be reproduced in PostgreSQL with row locks or compare-and-set constraints. The migration must add uniqueness constraints for duplicate active entries, event registrations, and notification/session identities.

## Authentication and Authorization Audit

Current identity flows:

1. Firebase creates or verifies the browser user.
2. Firebase returns an ID token.
3. Axios attaches the ID token to API requests.
4. FastAPI verifies it with Firebase Admin.
5. FastAPI looks up a Firestore profile for role, status, and campus.

Role values in the existing domain include `STUDENT`, `FACULTY`, `STAFF`, and `ADMIN`. Account status includes active/suspended-style behavior.

Profile and role protection already exists at a basic level: ordinary profile updates do not accept privileged role changes, and admin routes apply role checks. Campus-level checks exist in many domain services but must be systematically verified and normalized after the PostgreSQL migration.

The current browser strategy has no refresh-token/session implementation in FastAPI. A first-party migration should prefer HttpOnly secure cookies for refresh tokens and short-lived access tokens, or a separately documented bearer-token strategy with CSRF protections.

## AI/ML Audit

### Queue wait-time prediction

- Random Forest training is implemented in `backend/app/modules/queues/training.py`.
- Evaluation and metrics live in `backend/app/modules/queues/evaluation.py`.
- Prediction/loading/fallback logic is in `backend/app/modules/queues/prediction_service.py`.
- Versioned and integrity-checked joblib artifacts are managed by `backend/app/modules/queues/model_registry.py`.
- `ML_ARTIFACTS_DIR` defaults to `backend/.artifacts` and is configurable.
- Docker Compose persists artifacts at `/data/ml-artifacts`.
- Dedicated tests cover training, evaluation, registry, missing/corrupt artifacts, baseline fallback, prediction validation, reconciliation, analytics, alerts, and lifecycle behavior.

Missing/corrupt model handling should remain, with explicit model-version and fallback metadata in API responses.

### Lost & Found matching

- Matching is implemented with text preprocessing and TF-IDF/cosine similarity in `backend/app/modules/lost_found/matching_service.py`.
- The service compares compatible LOST/FOUND reports, likely under campus restrictions and thresholds implemented in the matching module/service.
- Dedicated tests cover matching thresholds and Lost & Found service behavior.
- Existing matching and notification behavior must be moved behind PostgreSQL-neutral service interfaces so route handlers do not access Firestore or train/models directly.

## Tests and Verification

Backend test inventory includes 58 listed test modules, including domain API/service/schema tests, queue lifecycle/analytics/training/prediction, notification outbox/FCM, Lost & Found, observability, security, rate limiting, and opt-in Firestore emulator tests.

Frontend test inventory includes 8 modules for app routing, auth context/forms, protected routes, theme, API client, landing page, and feature flows.

Existing CI workflows:

- `.github/workflows/backend-ci.yml` runs backend compile/tests and may prepare emulator/rules tests.
- `.github/workflows/frontend-ci.yml` runs Node lockfile installation, Vitest, ESLint, and production build.

No workflow currently provisions PostgreSQL or validates SQLAlchemy migrations. No end-to-end browser workflow suite has been identified.

Existing audit documents report a large backend suite and frontend Vitest/build success, but the evidence is primarily unit/mock/emulator testing. It should not be presented as production readiness or live Firebase/PostgreSQL verification.

## Configuration and Deployment

Backend configuration is centralized in `backend/app/core/config.py` and `.env.example`. It includes:

- Application environment and debug/log settings.
- CORS origins and preview origins.
- Firebase project, credential, and emulator settings.
- ML artifact directory.
- Rate-limiter settings.
- Notification outbox retry settings.
- ImageKit public/private keys and signed-URL expiry.

Frontend configuration includes:

- `VITE_API_BASE_URL`
- Firebase web API key
- Firebase auth domain
- Firebase project ID
- Firebase storage bucket
- Firebase messaging sender ID
- Firebase app ID

Deployment assets:

- `compose.yaml` defines API, frontend, and optional notification worker services.
- `backend/Dockerfile` is a Python runtime container.
- `frontend/Dockerfile` builds a Vite app and serves it with Nginx.
- `render.yaml` defines a Render backend configuration.
- `frontend/vercel.json` supplies SPA routing behavior.
- No PostgreSQL service or Alembic migration service exists in Compose or deployment manifests.

## Feature Integration Matrix

Status scale:

- **Complete**: meaningful implementation and focused coverage.
- **Partial**: backend or frontend is present but integration/verification is incomplete.
- **Missing**: no meaningful implementation for the requested migration target.
- **External**: implementation exists but live verification or provider setup remains blocked.

| Feature | Frontend | Backend API | PostgreSQL | Current integration | Test status | Missing/incomplete |
|---|---|---|---|---|---|---|
| Signup/login/logout | Firebase SDK | Firebase ID tokens | Missing | Partial | Mock/unit coverage | First-party signup/login, Argon2id, JWT, refresh sessions |
| Profile and profile update | Firebase-backed | Firestore profile | Missing | Partial | API/service tests | PostgreSQL profile model and protected-field rules |
| Role/status management | Firebase profile state | Firestore profile updates | Missing | Partial | RBAC tests | PostgreSQL roles, self-escalation prevention, campus authorization |
| Campus create/list/update | React admin UI | FastAPI/Firestore | Missing | Partial | API/service tests | Normalized campus tables and assignment audit migration |
| Campus assignment | React admin UI | Transactional Firestore | Missing | Partial | API/service tests | FK constraints and normalized assignment history |
| Queue list/detail/status | React UI | FastAPI/Firestore | Missing | Partial | Strong unit coverage | PostgreSQL transactions and remaining frontend operations |
| Queue join/position/cancel | Implemented | Implemented | Missing | Partial | Lifecycle tests | Duplicate concurrency and live end-to-end verification |
| Serve/complete | Missing focused UI | Implemented | Missing | Partial | Lifecycle/API tests | Staff operations UI and PostgreSQL transaction semantics |
| Queue analytics/insights | Limited/missing UI | Implemented | Missing | Partial | Analytics tests | Frontend analytics surfaces |
| Queue ML prediction | Not fully explained | Implemented/fallback | Missing | Partial | Strong ML tests | PostgreSQL history linkage and visible fallback/model-version UI |
| Lost & Found reports | Implemented | Implemented | Missing | Partial | Strong tests | PostgreSQL normalization and live workflow verification |
| Lost & Found images | Implemented | ImageKit/Firestore | Missing | External | Mock/unit/live test evidence | Move private metadata/storage relation to PostgreSQL; keep provider optional |
| Lost & Found claims | Implemented | Implemented | Missing | Partial | Strong tests | PostgreSQL referential constraints and live workflow |
| Lost & Found matching | Matching UI exists | TF-IDF service | Missing | Partial | Matching tests | PostgreSQL report matching persistence and notification integration |
| Announcements | Implemented | Implemented | Missing | Partial | API/service tests | PostgreSQL roles/campus filtering and live workflow |
| Events | Implemented | Implemented | Missing | Partial | Strong tests | PostgreSQL capacity/registration constraints and live workflow |
| Notifications | Implemented list/preferences | Firestore/FCM outbox | Missing | Partial | Strong unit tests | PostgreSQL outbox/devices/preferences and live FCM/device delivery |
| Browser push | Missing | FCM provider only | Missing | Missing | Mock FCM tests | VAPID, service worker, permission flow, and dedicated test device |
| Dashboard | Implemented | Uses existing APIs | Missing | Partial | Frontend tests | Role-specific correctness and live PostgreSQL data |
| Admin overview/user management | Implemented partly | Implemented partly | Missing | Partial | Frontend/RBAC tests | Full admin operations, PostgreSQL audit, live verification |

## Incomplete, Disconnected, and Broken Areas

Known migration blockers and gaps:

1. Primary authentication is fully Firebase-dependent.
2. Primary application data is fully Firestore-dependent.
3. PostgreSQL, SQLAlchemy, Alembic, and async database sessions do not exist.
4. The frontend has no first-party refresh/logout/session implementation.
5. Browser push is unavailable; live FCM remains external verification.
6. The notification worker and outbox depend on Firestore and optional FCM.
7. The queue frontend does not expose serve/complete, analytics, insights, reconciliation, model training, or alert evaluation consistently.
8. The dashboard may present admin-oriented queries to non-admin faculty/staff users.
9. Health/readiness is tied to Firestore rather than a PostgreSQL readiness contract.
10. Deployment/Compose have Firebase secret mounts and ML volume persistence but no PostgreSQL service or migration startup.
11. CI does not provision PostgreSQL or run Alembic migrations.
12. Existing tests heavily mock Firebase/Firestore and do not constitute live end-to-end PostgreSQL verification.
13. Live browser workflows, production Firebase behavior, FCM delivery, and real hosting are not fully verified.

## Migration Risks

| Risk | Impact | Required control |
|---|---|---|
| Identity migration without UID/ID mapping | Duplicate or orphaned profiles, lost ownership | Define reversible identity mapping and staged profile migration before cutover |
| Firestore data migration during active use | Lost writes or split-brain state | Use read-only cutover window, export snapshots, reconcile counts, and dual-run only where practical |
| Password migration | Firebase-only password data cannot be recovered | Require password reset/re-registration; never invent password hashes |
| Refresh-token/session security | Session theft or CSRF | HttpOnly cookies, short-lived access JWT, rotating refresh tokens, revocation, strict CORS/CSRF |
| Queue concurrency | Double join or incorrect counters | PostgreSQL uniqueness constraints, row locks, transactions, and idempotency checks |
| Event capacity race | Overbooking | Transactional row lock or conditional capacity update with unique registration constraint |
| Notification at-least-once behavior | Duplicate sends | Keep outbox statuses/fencing, provider idempotency where available, and retry/backoff |
| Lost & Found image migration | Broken/private images | Preserve provider IDs and signed URL rules; migrate metadata before replacing URLs |
| ML artifact portability | Predictions fail after deploy | Preserve model registry/version metadata and verify artifact integrity at startup/load |
| In-memory rate limiting | Inadequate distributed protection | Decide Redis/shared-store scope or document single-instance limitation |

## Architecture Proposal

Recommended target architecture:

- FastAPI application factory with a versioned API router.
- PostgreSQL as the primary application database.
- SQLAlchemy 2.0 declarative models and AsyncPG or a justified sync SQLAlchemy driver.
- Alembic migration ownership and repeatable migration validation.
- Pydantic v2 schemas separated from database models.
- FastAPI repositories/services for feature operations.
- First-party users, roles, campuses, refresh sessions, and audit tables.
- Short-lived JWT access tokens and rotating refresh tokens.
- HttpOnly secure refresh cookie plus CSRF protection or a fully documented bearer-token alternative.
- Firebase/Firebase Admin retained only for optional FCM and external-service configuration.
- Firestore kept as an explicit legacy source during migration, not as an application runtime dependency after cutover.
- Existing queue and Lost & Found ML code retained behind service interfaces.
- PostgreSQL notification outbox and optional FCM provider implementation.

## Data Migration Strategy

No existing data will be migrated or deleted automatically.

The migration requires a documented, approved runbook with:

1. A schema inventory and export snapshot of every Firestore collection/subcollection.
2. A reversible export format and row-count comparison report.
3. Stable mapping from Firebase UID to PostgreSQL user ID and external legacy UID fields.
4. Firebase password reset/re-registration strategy for passwords that cannot be exported.
5. Staged data import in dependency order: campuses, users/roles/assignments, queues/counters/entries, reports/claims/images, announcements/events/registrations, notifications/devices/preferences/outbox/audit.
6. Duplicate and orphan checks before cutout.
7. Transactional PostgreSQL imports for critical entities.
8. A read-only cutover window or explicit dual-run reconciliation procedure.
9. An ability to verify and roll back routing without deleting the legacy source.
10. Backup/restore evidence before production migration approval.

## Proposed Implementation Sequence

1. **Foundation**: application factory, PostgreSQL environment, SQLAlchemy/Alembic, session and migration setup, structured error contract.
2. **Identity**: users/roles/campus models, Argon2id, JWT access/refresh sessions, cookies/CSRF, account and campus authorization.
3. **Domain migration**: campuses and assignments, then queues, Lost & Found, announcements, events, notifications.
4. **Outbox and devices**: PostgreSQL outbox and optional FCM provider.
5. **AI integration**: PostgreSQL-neutral queue prediction and Lost & Found matching interfaces.
6. **Frontend**: replace Firebase auth/API token handling, add refresh recovery and complete missing operations.
7. **Verification**: disposable PostgreSQL integration/E2E workflows and migration checks.
8. **CI/CD**: PostgreSQL services, migration validation, lint/type/test/build, and security checks.
9. **Docker/deployment**: PostgreSQL service, migration startup policy, secrets, backup, and Render/Vercel documentation.
10. **Hardening**: distributed limits, CORS/CSRF, uploads, audit, backup/restore, readiness, and final evidence matrix.

## Phase 2 PostgreSQL Schema Status

The additive PostgreSQL schema is now modeled in `backend/app/models/` and installed by Alembic revision `20261225_0002`. It includes users, legacy Firebase UID mapping, roles/status, campuses and assignment history, authentication sessions and refresh-token records, queues/counters/entries, Lost & Found reports/images/claims/matches, announcements, events/registrations, notifications/preferences/devices/outbox/delivery records, and audit logs.

This schema is not used by existing Firebase routes or services. Existing API contracts and response shapes remain unchanged until a later migration phase.

No Firestore data was migrated or deleted.

## Phase 5 Campus Migration Status

Campus CRUD and student-campus assignment are available through the additive
`/api/v1/auth-v2/campuses/*` routes and use the existing PostgreSQL `campuses`,
`users`, and `campus_assignments` tables. The legacy Firebase campus and admin
user routes remain enabled. No Firestore campus, user, or assignment data was
copied, changed, or deleted. See [CAMPUS_MIGRATION.md](CAMPUS_MIGRATION.md) for
the preserved contract and rollback boundary.

## Estimated Scope

- **Backend database foundation and migrations:** high.
- **Authentication and authorization:** high.
- **Feature migration:** high, spread across 7 feature groups.
- **Frontend auth/session integration:** medium to high.
- **Frontend workflow completion:** medium.
- **AI interface integration:** medium.
- **Testing/CI/Docker/deployment:** high.
- **Documentation/security hardening:** medium.

The project should be migrated by controlled checkpoints. Existing files and test suites should be preserved until each replacement is verified. Firebase dependencies should be retained only for FCM or an explicitly documented legacy migration period.

## Approval Gate

Phase 0 is complete at the documentation level. Implementation of Phase 1 and later phases must wait for explicit approval.
