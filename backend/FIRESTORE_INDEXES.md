# Firestore Indexes

## Status

The repository now contains a deployable `firestore.indexes.json` manifest and a
`firebase.json` emulator/CLI configuration. No Firebase project is automatically
selected and no index has been deployed or remotely verified.

## Manifest Coverage

The manifest covers composite queries in:

- `announcements`: campus/status/published time and optional target-role filter.
- `events`: campus/status/ending time and optional target-role filter.
- `lost_found_reports`: reporter lookup, matching candidates, and supported
  equality/date combinations.
- `lost_found_claims`: report/campus, claimant, and active-status lookups.
- `notifications`: user/creation time and unread lookup.
- `user_devices`: user/active-device lookup.
- `queue_entries`: queue/status/token, queue/status, and student/status lookups.
- `queues`: campus/active lookup.
- `notification_outbox`: pending/retry time and stale processing lease queries.
- `campuses`: the active-campus equality filter uses Firestore's implicit
  single-field index and needs no composite entry.

Subcollection queries that only order by document name or
`registeredAt` do not require a new composite collection index. The event
`registrations` subcollection remains paginated by bounded snapshots.

Dynamic Lost & Found report filters are covered for common campus plus
report-type/category/status/location combinations and `lostFoundDate` bounds.
Firebase can request an additional exact index if a new filter combination
appears in production logs.

## Firestore Security Rules and Emulator

The Firestore integration tests are opt-in. Normal `python -m pytest -q`
runs unit tests without requiring an emulator. The integration fixture refuses
to connect unless the Firestore emulator host is loopback-only and the Firebase
project ID is `demo-campusloop-emulator`. It also refuses to use an already
initialized Firebase app for a different project.

`firebase.json` loads `firestore.rules` into the emulator. The rules deny all
client Firestore access: inspection confirmed the frontend uses Firebase
Authentication but sends profile and application-data requests through the
FastAPI API; it has no direct Firestore SDK operations. Do not add a direct
client operation without first designing and testing a narrowly scoped rule.
Firebase Admin SDK calls made by the backend bypass these rules, so API
authentication, role, ownership, and campus checks remain mandatory.

Rules tests use a separate Node test package pinned independently from the
frontend Firebase SDK. From the backend directory, install it once with
`npm ci --prefix tests/rules`. With the Firestore emulator running, execute
`npm test --prefix tests/rules`. Tests exercise anonymous clients and
STUDENT/FACULTY/ADMIN token claims against profiles, campus data, queues,
registrations, notifications, Lost & Found, audit, device, and outbox
documents. All client requests are expected to be denied because the app has
no direct Firestore client use. One test uses the SDK's rules-disabled context
to seed and clean up its own fixture; that is not a client permission or a
test of Admin SDK behavior. The separate Python emulator integration tests
exercise the backend's actual Admin SDK operations.

Start the Firestore and Auth emulators from the backend directory in one PowerShell
terminal:

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
npx firebase-tools emulators:start --only firestore,auth --project demo-campusloop-emulator
```

In a second terminal, set the opt-in and emulator environment, then run only
the integration module:

```powershell
$env:APP_ENV = "testing"
$env:RUN_FIRESTORE_EMULATOR_TESTS = "1"
$env:FIREBASE_PROJECT_ID = "demo-campusloop-emulator"
$env:FIRESTORE_EMULATOR_HOST = "127.0.0.1:8080"
$env:FIREBASE_AUTH_EMULATOR_HOST = "127.0.0.1:9099"
Remove-Item Env:GOOGLE_APPLICATION_CREDENTIALS -ErrorAction SilentlyContinue
python -m pytest -q tests/integration/test_firestore_emulator.py
```

The integration module validates Firebase Auth emulator user operations and
ID-token verification through the API, profile persistence, student-versus-
ADMIN RBAC, campus assignment and audit logs, campus-scoped event queries,
event registration transactions and capacity enforcement, queue join, status
and lifecycle transactions, Lost & Found campus isolation, and notification
outbox persistence and retry scheduling. It uses unique document IDs and
removes only documents created by each test. Push sending is mocked; no
external services are used.

The emulator port is defined in `firebase.json`. When the opt-in variable is
unset or not `1`, these tests are skipped and ordinary unit tests remain
independent of Firebase Emulator and production credentials.

## Index Deployment

No remote state was inspected and no deployment was performed.

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
firebase login
firebase deploy --only firestore:indexes --project <firebase-project-id>
```

To preview the configuration without deploying:

```powershell
firebase emulators:start --only firestore --project demo-campusloop-emulator
```

Firebase CLI project selection is intentionally not stored in `.firebaserc`.
Any production deployment must be an explicit approved operation.

## Verification and Troubleshooting

Run:

```powershell
firebase deploy --only firestore:indexes --dry-run --project <firebase-project-id>
```

Support for `--dry-run` depends on the installed Firebase CLI version. If the
CLI reports that a query needs an index, copy the exact missing-index shape into
this manifest only after confirming it corresponds to a real application query.
