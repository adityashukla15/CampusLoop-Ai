# CampusLoop AI Production Readiness Tracking

## Phase 0 Baseline

Audit date: 2026-12-20
Baseline branch: `main`

No implementation phases are started by this document. External live-service
verification remains unverified unless explicitly marked otherwise.

## Baseline Test Results

| Check | Result | Evidence |
|---|---|---|
| Backend suite | 759 passed, 5 skipped | Emulator integration tests are opt-in; five emulator tests were skipped |
| Frontend tests | 28 passed across 6 files | Vitest |
| Frontend lint | Passed | ESLint |
| Frontend build | Passed | Vite build; generated bundle is approximately 859 KB and emits a chunk-size warning |
| `git diff --check` | Passed | Existing line-ending warnings only |

## P0 Findings

| Finding | Current implementation status | Evidence | Risk | Required changes | Tests required | External requirements | Verification |
|---|---|---|---|---|---|---|---|
| Firebase/Firestore emulator and live integration | Emulator verified for tested flows | `backend/tests/integration/test_firestore_emulator.py` uses the dedicated `demo-campusloop-emulator` project, loopback-only hosts, anonymous Firebase credentials, and test-owned cleanup. It covers Auth ID-token verification, API RBAC, profiles, campus assignment/audit, queue lifecycle, event registration, Lost & Found isolation, and notification outbox persistence. | Emulator results do not prove production Firebase behavior. | Continue with separately approved live-service verification when safe credentials and test resources are configured. | Emulator suite and separately authorized live-service verification. | Firebase CLI and Java for local emulator; approved test project credentials only for future live testing. | Focused emulator suite passed: 10 passed. Full backend regression passed: 759 passed, 10 emulator tests skipped under the explicit opt-out run. No production service was used. |
| Notification outbox worker | Implemented; deployment required | `backend/app/workers/notification_outbox_worker.py` runs bounded batches with polling and signal-based shutdown. Firestore transactional claims now carry fencing tokens; finish/retry writes verify ownership. Existing per-device SENT records reduce duplicate retries. | FCM is at-least-once; a crash after provider acceptance can still create duplicate sends. `SENT` indicates API acceptance, not device receipt. | Deploy a supervised worker process and configure production ADC/Firestore/FCM. | Worker loop, shutdown, retries, atomic/concurrent claims, stale recovery, fencing, and full backend regression tests. | Supervised worker deployment and FCM-enabled Firebase project. | Focused outbox/FCM tests: 60 passed; full backend regression: 766 passed, 10 skipped. Live FCM/device delivery and worker deployment remain unverified. |
| ML artifact storage | Local-only versioned storage implemented | `backend/app/modules/queues/model_registry.py` uses configurable `ML_ARTIFACTS_DIR` (default `backend/.artifacts/`), immutable version files, an atomic current-version manifest, metadata, and SHA-256 integrity checks before deserialization. Legacy unversioned files remain loadable and are migrated to a checksummed manifest. | Artifacts are local to one filesystem; loss of that storage or multiple independent instances can result in missing models. Joblib artifacts must only come from the trusted backend. | Use persistent local storage for the deployment runtime and plan backup/retention if artifacts become important. Cloud storage is intentionally out of scope. | Directory configuration/creation, version selection, concurrent writes, legacy compatibility, missing/corrupt artifact fallback, integrity, and prediction regression tests. | Writable local directory only; no cloud credentials or external storage service. | Focused ML artifact/training/prediction tests: 38 passed. Full backend suite: 777 passed, 10 skipped. No production deployment or live service verification. |
| Firestore security rules | Deny-by-default client rules implemented and emulator-verified | `backend/firestore.rules` denies all direct client reads and writes. The frontend uses Firebase Auth but no Firestore client SDK operations; application data flows through FastAPI. `backend/firebase.json` loads the rules into the emulator. Backend Admin SDK calls bypass rules and continue to rely on API authorization. | Any future direct client Firestore feature needs a narrowly scoped, reviewed rule; Admin SDK access still requires backend authorization. | Keep direct client Firestore disabled unless a documented feature requires a specific allow rule; test every change in the rules emulator. | Firestore Rules SDK emulator coverage for unauthenticated, STUDENT, FACULTY, ADMIN, self-role/campus escalation, campus isolation, and protected collections. Separate Python emulator coverage exercises backend Admin SDK behavior. | Firebase CLI and Java for local emulator tests only; no production deployment. | Rules Emulator tests: 4 passed. Existing backend Auth/Firestore Emulator integration tests: 10 passed. Backend regression: 777 passed, 10 emulator tests skipped. Frontend regression: 28 passed. No rules deployment or production access. |
| API rate limiting | Single-process in-memory limiter implemented | `backend/app/core/rate_limit.py` provides a thread-safe sliding window, verified-user identity for authenticated writes, socket-IP limits for auth verification/profile sync, forwarded-header rejection, expiry cleanup, and a bounded key count. High-risk write routes have per-policy configuration; health/read endpoints are not globally limited. | Counters reset on restart and are not shared across processes/instances; a client can change IP outside a trusted proxy context. Not suitable as distributed production protection. | Retain only for the current single-instance local/demo deployment. Multi-instance deployment requires separately reviewed shared limiting. | Under/over limit, Retry-After/headers, window expiry, per-user/per-IP identity, forwarded header handling, policy separation, concurrent requests, stale cleanup, health exemption, disabled setting, and route coverage. | None; in-process memory only. | Focused rate-limit tests: 11 passed. Backend regression: 777 passed, 10 skipped. Frontend regression: 28 passed. No external service used. |

## P0 Phase 6 — External Service Verification

**Scope:** Verify existing Firebase Authentication, Firestore Admin SDK,
ImageKit, Firebase Cloud Messaging, and browser-push integrations against
their real services only when suitable credentials/test resources are
available and the user explicitly approves each operation that creates a
remote resource, changes remote data, or sends a real notification. No
production-wide data changes, deployment, paid upgrades, or new subscriptions
are in scope.

| Service | Verification checklist | Safety requirements | Status |
|---|---|---|---|
| Firebase Authentication | Test signup/login with a consented test account; validate its ID token against the configured project; exercise authenticated API access and RBAC. | Use only an explicitly approved local test account; do not create/delete accounts or change remote state without approval. Never print tokens or credentials. | Mocked token/RBAC tests passed locally. Live test not run: dedicated test email/password and web API key were absent from the current process configuration. The attached frontend `.env` was not inspected. |
| Firestore | Verify Admin SDK reads/writes against the configured project using an isolated test document/collection. | Read only the test-owned namespace; never enumerate, overwrite, or delete existing user/application data. Create, change, and clean up only test-owned documents with approval. | Live verification passed on the configured project: one uniquely named test document was created, read, updated, and deleted after verifying its ownership marker. No existing data was enumerated or modified. Dedicated emulator integration was previously verified (10 tests); this Phase 6 run skipped the 10 opt-in emulator tests. |
| ImageKit | Verify configuration/authentication, upload, private-file metadata, and signed URL generation. | Dedicated test folder and disposable image only; delete only resources created by the test and only when safe/approved. No bulk uploads. | Live verification passed: one synthetic PNG was uploaded to the dedicated Phase 6 folder, provider metadata confirmed it was private, an HTTPS signed URL was generated, and the exact test file was deleted. No URL or credential was printed. |
| Firebase Cloud Messaging | Verify configuration and provider send behavior using a dedicated test device token. | No real-user recipients; no sends without explicit approval; never expose tokens or credentials. Provider acceptance is not proof of device receipt. | Mocked send/retry behavior passed locally. Live send not run: no dedicated test-device token was configured in the current process. No message was sent. |
| Browser push | Inspect VAPID configuration, service-worker registration, permission handling, and delivery. Perform a real browser/device test only when supported test hardware and configuration exist. | Request permission/send only with explicit approval and a dedicated test browser/device. | Unavailable in the inspected frontend: no VAPID use, service-worker registration/file, browser permission request, or web FCM token flow was found. The notifications UI states live delivery is not enabled. Real delivery remains pending implementation/configuration and a test browser/device. |

Safe local backend checks for Phase 6: **60 passed, 10 skipped** across
authentication, RBAC, ImageKit, FCM, notification persistence, and the opt-in
Firestore emulator module. The 10 skipped tests were not run because the
emulator opt-in was not enabled in this safe local run. Frontend tests:
**28 passed**. These local test runs made no live external-service calls;
approved live Firestore and ImageKit checks are reported separately above.
Mocked/unit results do not count as real-service verification. Results are
classified as **verified**, **mocked**, **unavailable**, or **pending**; no
mocked test is represented as successful live integration.

## P1 Infrastructure and Operations

| Finding | Current status | Evidence | Required changes | Verification |
|---|---|---|---|---|
| Frontend CI | Implemented | `.github/workflows/frontend-ci.yml` runs frontend tests, ESLint, and production build on pull requests and pushes to `main`, using Node.js 24, `npm ci`, lockfile caching, and read-only repository permissions. | GitHub-hosted workflow execution remains pending a future pull request or push. | Local frontend tests: 28 passed; ESLint passed; Vite production build passed with existing large-chunk warning. Workflow execution was not triggered. |
| Monitoring and observability | Completed with local, zero-cost observability | API-generated request IDs appear in response headers and logs; structured loggers redact sensitive values; `/api/v1/health` is liveness, `/api/v1/ready` checks Firestore; `/api/v1/metrics` exposes aggregate HTTP/Firestore-readiness/ML-fallback metrics; outbox worker logs bounded batch outcome/duration metrics. | Metrics are process-local and unauthenticated, with no external monitoring, tracing, alerting, or shared aggregation. Restrict network access before exposure beyond a trusted environment. | Focused health/observability/config/logging/outbox-worker tests: 48 passed; backend regression: 796 passed, 10 skipped. Runtime health and aggregate metrics passed through the API and Nginx proxy. Runtime readiness could not complete because the isolated Firebase Emulator was unavailable; the request timed out at Nginx (504). Readiness success/failure behavior passed in unit tests. |
| Docker and deployment | Optional local Docker Compose setup implemented | `backend/Dockerfile` runs the API as a non-root user with a liveness healthcheck; `frontend/Dockerfile` builds static assets with Node 24 and serves them using unprivileged Nginx with SPA fallback, healthcheck, and same-origin API proxy. Root `compose.yaml` binds both services to loopback, persists local ML artifacts, and provides an opt-in notification-worker profile. `.dockerignore` files exclude secrets and development files. | No cloud deployment, hosting-provider manifest, emulator container, or automated deployment is included. Configure trusted credentials locally before Firebase-backed use. | Compose validation passed with and without frontend env-file interpolation. Frontend and API image builds passed; local frontend tests (28), lint, and build passed. Both runtime containers reached healthy status; frontend health/root/deep-link fallback, API proxy/request ID, and metrics passed smoke tests. Readiness via proxy returned 504 because no Firebase Emulator was available. Containers remain running on loopback ports 15173 (frontend) and 18000 (API); no production credentials or Firebase project were used. |
| README and documentation | Expanded setup and architecture documentation added | Root README now provides a project overview and quick start; `docs/DEVELOPMENT.md` covers architecture, prerequisites, environment variables, API groups, testing, and troubleshooting. Frontend/API mapping and external verification status were reconciled with current routes and Phase 6 evidence. | Keep route/configuration references synchronized with future implementation changes. | Documentation links and route names checked against tracked files and generated FastAPI OpenAPI paths; `git diff --check` passed. |

## P2 Findings

| Finding | Current status | Evidence | Required changes | Verification |
|---|---|---|---|---|
| Frontend bundle size | Route-level splitting implemented | All page routes are lazy-loaded behind an accessible Suspense fallback. The production entry chunk is 507.55 KB (159.42 KB gzip); page chunks are emitted separately. The entry chunk still triggers Vite's 500 KB warning. | Consider further dependency-level splitting if initial-load budgets require it. | Frontend tests, lint, and Vite production build passed. |
| Unbounded list queries | Bounded pagination implemented on audited list routes | Added page limits and optional, scope-validated document-ID cursors while retaining existing response shapes; unread notification counts use Firestore aggregation. | Clients should request subsequent pages using the last item's document ID as `start_after`. | Backend pagination and API tests passed. |
| Queue counter reconciliation | Admin-only dry-run and explicit repair implemented | Per-queue scan capped at 5,000 entries; incomplete scans cannot repair. Repair uses a counter-version transaction guard and writes an audit record. | Review the report before explicitly requesting repair; rerun after a concurrency conflict. | Reconciliation tests cover dry run, repair, authorization, conflicts, truncation, and audit writes. |

## External Service Status

| Service | Status | Evidence |
|---|---|---|
| Firebase Authentication | Not live verified | Backend implementation and unit/API tests exist; emulator/live credentials are unavailable in this checkpoint |
| Firestore | Emulator implementation present; live integration not verified | Dedicated-project and loopback guards exist in emulator tests |
| FCM | Unit-tested only | Notification tests mock Firebase Messaging; no live token or delivery verification |
| ImageKit | Unit-tested only | Integration and private-image code exist; no live upload/sign/delete verification |
| Redis/rate limiting | Not configured | No implementation or dependency is present |
| Persistent ML storage | Local filesystem only | Configurable local directory; no cloud service or shared multi-instance storage |
| Monitoring | Local process metrics and structured logging only | See P1 Monitoring and Observability; no external monitoring provider, alerting, or shared metrics store configured |

## Phase Checkpoints

- Phase 0 baseline audit: completed.
- P0 Phase 1 Firebase Emulator testing: completed; focused emulator tests and
  backend regression results are recorded above.
- P0 Phase 2 Notification Outbox Background Worker: implementation and
  automated tests completed. Focused notification tests: 60 passed. Full
  backend suite: 766 passed, 10 skipped. Production worker deployment and live
  FCM/device delivery are not verified.
- P0 Phase 3 ML Artifact Storage: local-only versioned artifact storage,
  integrity checks, configuration, and automated tests implemented. Focused
  tests: 38 passed. Full backend suite: 777 passed, 10 skipped. No cloud
  infrastructure was introduced.
- P0 Phase 4 Firestore Security Rules: deny-by-default rules and emulator
  coverage implemented. Focused rules tests: 4 passed; existing backend
  emulator integration: 10 passed; backend regression: 777 passed, 10 skipped;
  frontend regression: 28 passed. No rules deployment performed.
- P0 Phase 5 API Rate Limiting: configurable, bounded in-memory sliding-window
  limits added to sensitive write/auth routes. Focused tests: 12 passed;
  backend regression: 789 passed, 10 skipped; frontend regression: 28 passed.
  No Redis, paid service, or external infrastructure added.
- P0 Phase 6 External Service Verification: scope and safety checklist defined;
  safe local checks completed (backend: 60 passed, 10 skipped; frontend: 28
  passed). Approved live Firestore isolated-document and ImageKit private-upload/
  signed-URL checks passed with exact test-resource cleanup. Firebase Auth and
  FCM live checks remain pending test account/web API key and dedicated device
  token configuration. Browser push is unavailable in the current frontend
  implementation; no user notification was sent.
- Phase 7 Monitoring and Observability: process-local aggregate HTTP, dependency,
  and ML metrics; generated request correlation IDs; and worker batch outcome/
  duration logs implemented. Focused tests: 65 passed; backend regression:
  796 passed, 10 skipped; frontend regression: 28 passed. No external
  monitoring service or paid infrastructure added.
- Phase 8 and later phases: not started.
- P1 item 1 — Frontend CI: workflow added in
  `.github/workflows/frontend-ci.yml`. Local tests: 28 passed; lint and build
  passed. The GitHub-hosted job was not run because no push or pull request was
  created. Remaining P1 item checkpoints follow.
- P1 item 2 — Monitoring and Observability: verified the existing local
  implementation; no additional code change was required. Focused tests: 65
  passed; backend regression: 796 passed, 10 skipped. No paid or external
  monitoring service is configured. P1 items 3–4 remain queued.
- P1 item 3 — Docker and Deployment: local Dockerfile, Compose API service,
  optional worker profile, healthcheck, non-root user, secret-excluding build
  context, and local deployment instructions added. The frontend Dockerfile
  uses a multi-stage Node 24/Nginx build, SPA fallback, healthcheck, and
  same-origin API proxy; Compose binds frontend and API to loopback and passes
  Vite configuration as build arguments. Compose validation passed both with
  and without frontend env-file interpolation. Frontend and API image builds
  passed; frontend tests: 28 passed; lint and local production build passed.
  The Docker image build surfaced Firebase dependencies requiring Node 24.12+,
  so the frontend image, CI runtime, and documented prerequisite were aligned
  to Node 24. Both frontend and API containers were started in an isolated
  Compose project, reached healthy status, and passed HTTP smoke checks for
  Nginx health, SPA fallback, same-origin API proxying, request IDs, and
  aggregate metrics. Firebase settings were forced to the demo emulator
  project, with backend `.env` and credential mounts excluded. Runtime
  Firestore readiness returned 504 because the Firebase CLI was unusable
  (cached CLI dependency `registry-url` missing) and no emulator was running;
  mocked readiness tests passed. Containers remain running on loopback ports
  15173 (frontend) and 18000 (API); nothing was deployed. P1 item 4 is
  documented below.
- P1 item 4 — Setup and Architecture Documentation: root README and
  `docs/DEVELOPMENT.md` added with setup, architecture, environment variables,
  API overview, tests, and troubleshooting. Updated frontend/API mapping and
  corrected stale external-verification notes. P1 items 1–4 are complete;
  P2 implementation is recorded below.
- Vercel + Render integration checkpoint — 2026-12-20: Vercel SPA fallback
  configuration and a Render web-service manifest were added. The Axios API
  resolver now requires an absolute HTTPS production API URL, normalizes trailing
  slashes and `/api/v1`, prevents loopback URLs, and uses a Vite `/api` proxy only
  in local development. Exact preview CORS origins are supported without
  wildcards. The configured Vercel root returned HTTP 200. Public Render health
  requests timed out and remain pending dashboard/deployment verification.
- Production audit checkpoint — 2026-12-20: the frontend production API fallback
  was corrected to same-origin `/api/v1` unless an HTTPS absolute API URL is
  configured explicitly. API and frontend response security headers, a 10 MB
  general request-body ceiling, and HSTS at the Nginx edge were implemented.
  Focused API/security tests pass. Final isolated backend regression: 813 passed,
  10 emulator-only tests skipped. Frontend: 31 tests passed, ESLint passed, and
  Vite production build passed. Live Firebase Authentication, FCM delivery,
  browser push, production rules deployment, and real hosting verification remain
  pending explicit external credentials and approval.
- P2 — Frontend bundle splitting, bounded list pagination, and queue-counter
  reconciliation: implemented. Frontend tests: 29 passed; ESLint and production
  build passed. The generated entry JavaScript is 507.55 KB (159.42 KB gzip)
  with route chunks emitted separately; Vite still reports the entry chunk
  above its 500 KB warning threshold. Focused backend P2 tests: 401 passed.
  Full backend regression: 811 passed, 10 skipped, 9 warnings. The skipped
  tests are opt-in Firebase Emulator tests and are not represented as emulator
  verification for this phase. Python compilation passed. The emulator and
  external services were not started or contacted.
