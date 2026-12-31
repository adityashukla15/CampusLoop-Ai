# Campus Feature Migration Contract

## Baseline Before Phase 5 Changes

This document records the existing campus API and behavior before introducing PostgreSQL-backed auth-v2 campus operations. Existing Firebase routes remain operational during the transition.

## Existing Firebase API Contract

All paths below are prefixed by `/api/v1`.

| Method | Path | Authentication | Authorization | Existing response/behavior |
|---|---|---|---|---|
| POST | `/campuses` | Firebase bearer token and active profile | ADMIN | 201, `CampusResponse`; duplicate code returns 409 `CAMPUS_CODE_ALREADY_EXISTS` |
| GET | `/campuses` | Firebase bearer token and active profile | Any active role; non-admin forced to active-only | List of `CampusResponse`, limit 1-100, document-ID `start_after` cursor |
| GET | `/campuses/{campus_id}` | Firebase bearer token and active profile | Any active role; inactive campus hidden except from ADMIN | `CampusResponse` or 404 `CAMPUS_NOT_FOUND` |
| PATCH | `/campuses/{campus_id}` | Firebase bearer token and active profile | ADMIN | Partial update; unique code; returns `CampusResponse` |
| PUT | `/campuses/{campus_id}/members/{uid}` | Firebase bearer token and active profile | ADMIN | `{uid, campus_id, campus_name}`; inactive campus 409; missing campus/user 404 |
| GET | `/admin/users` | Firebase bearer token and active profile | ADMIN | Filtered `AdminUserResponse` list with `uid`, role/status, campus and user metadata |
| PATCH | `/admin/users/{uid}` | Firebase bearer token and active profile | ADMIN | Updates role/status and/or assigns campus; self-role change blocked |

## Firestore Documents and Transactions

`campuses/{document_id}` stores:

- `name`, `code`, `description`.
- Nested `address` with `address_line1`, optional `address_line2`, `city`, `state`, `postal_code`, `country`.
- `contactEmail`, `contactPhone`, `isActive`.
- `createdAt`, `updatedAt` server timestamps.

`campus_codes/{code}` maps a globally unique campus code to `{campus_id}`. Campus creation and code changes use Firestore transactions to protect code uniqueness.

`users/{firebase_uid}` stores Firebase UID as the document ID and includes `email`, `displayName`, `photoURL`, `role`, `status`, `campusId`, `department`, `year`, and timestamps. Assignment transaction updates the user's `campusId` and `updatedAt`.

`campus_assignment_audit` stores `action`, `actorUid`, `targetUid`, `previousCampusId`, `newCampusId`, `campusId`, and `createdAt`. No assignment-history read API or UI exists today.

Reassigning to the already-assigned campus is idempotent and does not add an audit record. Existing Firestore values are neither copied nor deleted by Phase 5.

## Existing Frontend Dependencies

- `frontend/src/pages/admin/AdminPage.jsx` contains campus create/edit and student/user search, role/status management, and campus assignment controls.
- `frontend/src/services/services.js` currently sends `campusApi` and `adminApi` requests through the Firebase-authenticated shared API client.
- `frontend/src/pages/dashboard/DashboardPage.jsx` reads the auth profile's `campus_id` and `campus_name` to show campus assignment or pending state.
- The Firebase profile serializer exposes the legacy Firebase UID as `uid`; the PostgreSQL auth-v2 profile exposes UUID `id` and the frontend normalizes it to `uid`.

## PostgreSQL Model Mapping

Use existing Phase 2 models only:

- `campuses`: normalized address/contact fields, unique `code`, active status.
- `users`: PostgreSQL UUID identity, nullable `legacy_firebase_uid`, `campus_id`, role/status/profile.
- `campus_assignments`: `user_id`, `campus_id`, `actor_user_id`, `previous_campus_id`, and timestamps.

Assignment changes must lock the target user row, verify the destination campus is active, update `users.campus_id`, and append a `CampusAssignment` history row in one transaction. Reassigning to the same campus remains idempotent.

## Phase 5 Compatibility Plan

- Keep all existing Firebase `/campuses` and `/admin/users` routes untouched.
- Add PostgreSQL-backed operations under `/api/v1/auth-v2/campuses/*`, protected by the existing auth-v2 session and ADMIN role dependencies.
- Reuse existing campus request/response schemas and preserve response field names.
- Add a PostgreSQL user-search route within the auth-v2 campus namespace only to support the existing assignment UI; it returns PostgreSQL UUIDs as `uid` for compatibility with the component contract.
- In auth-v2 mode, the frontend uses these auth-v2 campus APIs. In Firebase mode, the current APIs remain active.
- Role and status management stays on the existing Firebase admin API in Firebase mode. In auth-v2 mode, those controls are read-only in this phase; campus assignment itself is PostgreSQL-backed.
- Dashboard campus display is based on the auth-v2 profile's `campus_id` and uses the existing presentation.

## Phase 5 Implementation Status

Implemented in `backend/app/repositories/campuses.py`, `backend/app/modules/campuses/postgres_service.py`, and `backend/app/api/v1/campuses_v2.py`:

- PostgreSQL-backed campus CRUD and active status updates.
- ADMIN-only member search and campus assignment.
- Row-locked campus and user assignment writes with `CampusAssignment` history.
- Non-admin campus list/detail scoping to the current assigned active campus.
- Auth-v2 UUID and `legacy_firebase_uid` target lookup for compatibility.
- Existing Firebase `/campuses/*` routes and Firestore services remain unchanged.

Frontend auth-v2 mode now uses the additive PostgreSQL campus routes for the existing admin campus workflow and dashboard/profile campus name lookup. Role and account-status edits remain disabled in this auth-v2 view because those user-management functions remain on the Firebase admin API in this phase.

## Data Reconciliation and Rollback

No production Firestore data is read, copied, updated, or deleted automatically. Existing Firebase users will not automatically exist in PostgreSQL, and a Firebase UID maps to a PostgreSQL user only when an explicitly approved later reconciliation/import creates a `legacy_firebase_uid` mapping.

Rollback is an explicit frontend setting change from `VITE_AUTH_PROVIDER=auth-v2` to `VITE_AUTH_PROVIDER=firebase`. This returns the UI to existing Firebase campus routes. PostgreSQL campus rows and assignment history remain untouched; they are not synchronized back into Firestore automatically.
