# CampusLoop AI Production Readiness Tracking

## Phase 0 Baseline

Audit date: 2026-12-07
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
| Frontend CI | Missing | `.github/workflows/backend-ci.yml` contains only backend jobs. `frontend/package-lock.json` exists. | Add frontend test, lint, and build workflow using `npm ci`. | Workflow syntax and job execution. |
| Monitoring and observability | Local process metrics and correlation logging implemented | API-generated request IDs appear in response headers and logs; `/api/v1/metrics` exposes aggregate HTTP/Firestore-readiness/ML-fallback metrics; outbox worker logs bounded batch outcome/duration metrics. | Metrics are process-local and unauthenticated, with no external monitoring, tracing, alerting, or shared aggregation. Restrict network access before exposure beyond a trusted environment. | Focused observability/health/worker/ML tests and backend regression; verify redaction, request correlation, metric contents, and unchanged liveness/readiness contracts. |
| Docker and deployment | Missing | No Dockerfile, Compose file, or hosting manifest is present. `backend/DEPLOYMENT.md` describes a future manual deployment. | Add container and worker deployment configuration, health checks, non-root runtime, and deployment documentation. | Static validation and local image build if Docker is available. |
| README and documentation | Partial | Root README is minimal. `backend/DEPLOYMENT.md`, `backend/NOTIFICATION_OUTBOX.md`, and `FEATURE_INTEGRATION_MATRIX.md` exist. | Expand setup, architecture, emulator, worker, storage, and deployment documentation. | Documentation review against implementation. |

## P2 Findings

| Finding | Current status | Evidence | Required changes | Verification |
|---|---|---|---|---|
| Frontend bundle size | Approximately 859 KB | Vite build emits a chunk-size warning. | Evaluate route-level splitting and lazy loading. | Rebuilt bundle and route smoke tests. |
| Unbounded list queries | Partially addressed | Several endpoints have limits, but all list behavior should be reviewed for stable cursor pagination and maximum page sizes. | Add consistent cursor pagination and limits while preserving response compatibility. | Endpoint/API tests. |
| Queue counter reconciliation | Missing | Queue transactions update counters and active mappings, but no reconciliation utility is present. | Add dry-run/report-only reconciliation, explicit repair authorization, and transaction/race safeguards. | Reconciliation tests for inconsistent counters. |

## External Service Status

| Service | Status | Evidence |
|---|---|---|
| Firebase Authentication | Not live verified | Backend implementation and unit/API tests exist; emulator/live credentials are unavailable in this checkpoint |
| Firestore | Emulator implementation present; live integration not verified | Dedicated-project and loopback guards exist in emulator tests |
| FCM | Unit-tested only | Notification tests mock Firebase Messaging; no live token or delivery verification |
| ImageKit | Unit-tested only | Integration and private-image code exist; no live upload/sign/delete verification |
| Redis/rate limiting | Not configured | No implementation or dependency is present |
| Persistent ML storage | Local filesystem only | Configurable local directory; no cloud service or shared multi-instance storage |
| Monitoring | Not configured | Structured logging exists only |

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
