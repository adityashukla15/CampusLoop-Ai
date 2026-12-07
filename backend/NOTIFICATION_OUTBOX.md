# Notification Outbox Operations

New in-app notifications and push jobs are created atomically in Firestore.
Jobs use a deterministic notification document ID, preventing duplicate jobs
for the same user and event key. Outbox documents contain only the notification
ID, recipient ID, status, attempt count, timestamps, claim metadata, and a safe
error code. Notification content is loaded from its in-app record when
processing; device tokens are never copied into the outbox.

## States and Retry Policy

- `PENDING`: ready now or waiting until `nextAttemptAt`.
- `PROCESSING`: leased to one worker until `claimedAt` becomes stale.
- `SENT`: FCM accepted requests for all eligible devices; device receipt is
  not confirmed.
- `SUPPRESSED`: current notification preferences prohibit push.
- `FAILED`: permanent failure or retry limit reached.

Temporary failures use exponential backoff capped by
`NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS`. The maximum attempt count, worker
batch size, polling interval, base delay, maximum delay, and stale lease
interval are configured using `NOTIFICATION_OUTBOX_*` environment variables
documented in `.env.example`.

Each claim receives a random fencing token. Claiming is transactional, and
completion and retry state changes are accepted only from the current token
owner. A worker can reclaim a `PROCESSING` job after its lease becomes stale.
The prior worker cannot overwrite the reclaimed job. Only safe failure codes
are persisted. Per-device successful delivery records are checked before
retrying, so devices already marked `SENT` are skipped.

## Recommended Scheduling Architecture

Run the dedicated worker as a separate supervised process, such as a separate
Kubernetes Deployment or equivalent managed worker service. This separates
background work from API request lifetimes and exposes no unauthenticated
worker endpoint. Each poll handles at most the configured batch size. A full
batch triggers another immediate batch; an idle batch waits for
`NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS`.

Multiple worker replicas are supported by Firestore transactional claims and
claim-token fencing. Configure the process manager to send SIGTERM for
graceful shutdown; an in-flight bounded batch completes before the process
exits.

From the backend directory, run:

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
python -m app.workers.notification_outbox_worker
```

The worker uses the same protected runtime configuration and ADC/workload
identity as the backend. Do not bake credentials into images or pass them in
command-line arguments. Configure batch size, polling interval, retry limit,
backoff and lease duration for the deployment.

An authenticated active `ADMIN` can still request one bounded batch through
`POST /api/v1/notifications/admin/outbox/process` for manual recovery. It is
not the recommended scheduler.

`firestore.indexes.json` contains the pending-retry and stale-lease query
indexes. Deploy indexes only through an approved Firebase CLI workflow; this
implementation does not deploy them.

## Delivery Semantics

The outbox and device delivery records provide durable, bounded at-least-once
delivery. An `SENT` result means the FCM API accepted the request; it does not
confirm that a device received or displayed it. FCM has no idempotency key for
sends, so a process crash after provider acceptance but before Firestore records
`SENT` can still result in a duplicate after stale-claim recovery. Successful
sends recorded before retry are skipped.
