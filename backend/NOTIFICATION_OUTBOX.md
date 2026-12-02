# Notification Outbox Operations

New in-app notifications and push jobs are created atomically in Firestore.
Jobs use the deterministic notification document ID as their outbox ID, so
repeated triggers cannot create another job for the same user and event key.
Outbox documents contain only the notification ID, recipient ID, status,
attempt counters, timestamps, and a safe error code. Notification content is
loaded from the in-app notification record when processing; device tokens are
never copied into the outbox.

## States and Retry Policy

- `PENDING`: ready now or waiting until `nextAttemptAt`.
- `PROCESSING`: leased to one worker until `claimedAt` becomes stale.
- `SENT`: all eligible device deliveries completed.
- `SUPPRESSED`: current notification preferences prohibit push.
- `FAILED`: permanent failure or retry limit reached.

The worker retries temporary failures with exponential backoff, capped by
`NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS`. The maximum attempt count, worker
batch size, base delay, maximum delay, and stale lease interval are configured
with the `NOTIFICATION_OUTBOX_*` environment variables in `.env.example`.
Only safe failure codes are stored. Device-specific successful delivery records
are checked before retrying so a partial retry does not resend to a device
already marked `SENT`.

## Running a Bounded Batch

An authenticated active `ADMIN` can request one bounded worker batch:

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "https://<backend-host>/api/v1/notifications/admin/outbox/process?batch_size=50" `
  -Headers @{ Authorization = "Bearer <admin-firebase-id-token>" }
```

Invoke this endpoint periodically through an approved operations process if
automatic retries are required. The endpoint processes no more than the
configured batch limit, returns only aggregate counts, and does not expose
notification contents, device IDs, or tokens. Worker failures are logged and
returned as a generic service-unavailable response.

`firestore.indexes.json` contains the pending-retry and stale-lease query
indexes. Deploy indexes only through the approved Firebase CLI workflow; this
implementation does not deploy them.

## Delivery Semantics

The outbox and device delivery records provide durable, bounded at-least-once
delivery. FCM does not provide an idempotency key for sends, so a process crash
after provider acceptance but before Firestore records `SENT` can still cause
one duplicate push on stale-job recovery. Successful sends recorded before a
later retry are skipped.
