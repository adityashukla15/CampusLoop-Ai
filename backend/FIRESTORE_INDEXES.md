# Lost & Found Firestore Composite Indexes

Status: **Not deployed or verified**. The following indexes correspond to the
current application queries and require deployment in the Firebase project.

## lost_found_reports

### Campus report filtering
- Collection: `lost_found_reports`
- Fields:
  - `campusId` ASC
  - `reportType` ASC
  - `status` ASC
  - `lostFoundDate` ASC
- Required by `/reports` when those filters are combined.
- `/reports` also supports `category` and `location` equality filters and date
  bounds. Those combinations are not all represented by one index; confirm each
  deployed composite index from the actual query or Firebase's missing-index
  diagnostic before production use.

### Campus and category filtering
- Collection: `lost_found_reports`
- Fields:
  - `campusId` ASC
  - `category` ASC
  - `lostFoundDate` ASC
- Required by: `/reports` category/date filtering combinations.

### Current user's campus reports
- Collection: `lost_found_reports`
- Fields:
  - `campusId` ASC
  - `reporterUid` ASC
- Required by: `/reports/my-reports`.
- Optional ordering: `createdAt` DESC if server-side ordering is added.

### Matching opposite-report candidates
- Collection: `lost_found_reports`
- Fields:
  - `campusId` ASC
  - `reportType` ASC
  - `status` ASC
  - `createdAt` DESC
- Required by: matching candidate retrieval, ordered by creation time for stable
  pagination.
- Retrieval scans all OPEN candidates in pages of at most 100. Ranking retains
  only the top 101 in memory; the endpoint returns the best 100 and sets
  `X-Matches-Truncated: true` when more matches were found. Candidate traversal
  is exhaustive, while the result cap is explicit and observable.

## lost_found_claims

### Report claim listing
- Collection: `lost_found_claims`
- Fields:
  - `reportId` ASC
  - `campusId` ASC
- Required by: report claim listing for report owners, STAFF, and ADMIN.

### Claimant's report claim listing
- Collection: `lost_found_claims`
- Fields:
  - `reportId` ASC
  - `campusId` ASC
  - `claimantUid` ASC
- Required by: claim listing for ordinary users, constrained to that user's
  claims at the Firestore query level.

### Duplicate active claim lookup
- Collection: `lost_found_claims`
- Fields:
  - `reportId` ASC
  - `claimantUid` ASC
  - `status` ASC
- Required by: duplicate active claim lookup using
  `status IN [PENDING, DISPUTED]` and a one-result limit.

### Claim review candidate query
- Collection: `lost_found_claims`
- Fields:
  - `reportId` ASC
  - `campusId` ASC
  - `status` ASC
- Required by: competing-claim review, cancellation, and report closure queries.
- Those queries filter `status IN [PENDING, DISPUTED]` and use bounded limits.
- Report closure is atomic with per-claim audit records and therefore accepts
  at most 249 active claims per transaction (Firestore's 500-write limit).
  Larger sets are rejected before writes with an explicit state error and
  require staff assistance; they are not partially closed.
- Approval rejects up to 248 competing claims in the same transaction (the
  reviewed claim, its audit, and report update consume three writes); larger
  sets are also rejected before writes.

## Non-atomic ImageKit operations

ImageKit side effects cannot participate in Firestore transactions. Uploads are
deleted if signing or metadata persistence fails. A failed cleanup is recorded
as `IMAGE_UPLOAD_CLEANUP_REQUIRED`, including its private provider file ID in
the internal audit collection; application logs use report/image IDs and do not
include provider identifiers. Image deletion first
removes metadata and writes an `IMAGE_DELETE_STARTED` audit record in one
transaction. Provider failure triggers transactional metadata restoration and an
`IMAGE_DELETE_FAILED` audit update. If restoration fails, the audit is marked
`IMAGE_DELETE_RECOVERY_REQUIRED` where possible and an actionable error is
logged; operators must reconcile the report metadata and private ImageKit file.
A process interruption after `IMAGE_DELETE_STARTED` also requires checking the
provider and reconciling the audit record.

## Deployment

No `firebase.json`, `.firebaserc`, or `firestore.indexes.json` is present in this
repository, so the command below requires Firebase project/index configuration
to be added first. No remote index state has been inspected.

```powershell
Set-Location C:\Users\LENOVO\CampusLoop-Ai\backend
firebase init firestore --project <firebase-project-id>
# Review/merge the required composite indexes into firestore.indexes.json.
firebase deploy --only firestore:indexes --project <firebase-project-id>
```

The Firebase CLI must be installed and authenticated. `firebase init firestore`
creates local configuration only; review/merge the indexes before deployment.
No production Firestore data or indexes were changed during this implementation.

# Announcements Firestore Composite Indexes

Deployment status: **Not deployed or verified**. No Firebase configuration or
index manifest is present in this repository, and no remote index state was
inspected. These are the composite index shapes for the announcement feed
queries implemented in `app/modules/announcements/service.py`.

## announcements

### Campus-wide published announcement feed (ADMIN)
- Collection: `announcements`
- Fields:
  - `campusId` ASC
  - `status` ASC
  - `publishedAt` DESC
- Required by: `GET /api/v1/announcements` for ADMIN users.
- The ADMIN feed does not apply an audience-role filter.

### Audience-targeted published announcement feed
- Collection: `announcements`
- Fields:
  - `campusId` ASC
  - `status` ASC
  - `targetRoles` ARRAY_CONTAINS
  - `publishedAt` DESC
- Required by: `GET /api/v1/announcements` for STUDENT, FACULTY,
  and STAFF users.
- `targetRoles` is filtered using `array_contains`.

### Feed expiry and pagination behavior
- Feed queries filter by campus and PUBLISHED status, then order by
  `publishedAt` DESC.
- Expired announcements are filtered in application code after each
  Firestore page is retrieved. This avoids expired documents consuming
  the requested result limit.
- The service fetches pages of at most 100 documents and uses snapshot-based
  `start_after` pagination until the requested number of valid results is
  collected or no more documents remain.
- `expiresAt` is not part of the Firestore query and does not require an
  index for the current feed implementation.
- Firestore document name ordering provides the final tie-breaker for
  documents with equal ordered field values.

# Events Firestore Composite Indexes

Deployment status: **Not deployed or verified**. No Firebase configuration or
index manifest is present in this repository, and no remote index state was
inspected. The shapes below correspond to the actual query in
`app/modules/events/service.py`.

## events

### Campus-wide upcoming published event feed (ADMIN)
- Collection: `events`
- Fields:
  - `campusId` ASC
  - `status` ASC
  - `endsAt` ASC
- Query: equality filters on `campusId` and `status`, range filter
  `endsAt > now`, ordered by `endsAt` ASC and document name ASC.
- Used by: ADMIN event feeds, which do not filter `targetRoles`.
- The REST feed accepts `start_after` as an event document ID; the service
  validates that cursor belongs to the same campus and visible feed.

### Audience-targeted published event feed
- Collection: `events`
- Fields:
  - `campusId` ASC
  - `status` ASC
  - `targetRoles` ARRAY_CONTAINS
  - `endsAt` ASC
- Query: the same campus/status equality and `endsAt > now` range filters,
  plus `targetRoles array_contains <current role>`, ordered by `endsAt` ASC and
  document name ASC.
- Used by: STUDENT, FACULTY, and STAFF event feeds.

### Event query/index scope
- The event feed filters and orders on `endsAt`; it does not currently filter
  or order on `startsAt`. No `startsAt` composite index is required by the
  current service query. Registration checks `startsAt` in application code
  after reading one event document.
- Attendee listing reads the event's `registrations` subcollection ordered by
  `registeredAt` ASC and document name ASC, without additional field filters.
  The REST attendee feed accepts `start_after` as a registration document ID.
  Cancellation notification enumeration orders that same subcollection by
  document name only. Neither query introduces a composite index requirement.
- The audience feed uses an array membership filter on `targetRoles`; the
  campus-wide ADMIN feed does not.

## Deployment

The index shapes above are documentation only. Firebase initialization,
deployment, and remote index verification were not performed. Add/review an
index manifest and deploy indexes through the project's approved Firebase
workflow before relying on these composite queries in a configured environment.

## Event notification delivery

Event registration and cancellation notifications are best-effort and are
attempted only after the corresponding Firestore transaction commits. They
reuse the existing notification service and stable event keys; duplicate
in-app notification records are suppressed. Delivery failures do not undo
the committed event operation. There is no transactional outbox or retry
worker, so a process failure, notification persistence failure, or failed
attendee enumeration can result in a notification being missed. Push delivery
is also best-effort; a failed push is not retried by replaying the same
idempotency key.
