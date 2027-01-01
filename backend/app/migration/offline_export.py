"""Parse and expose offline Firestore JSONL exports for migration."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select, text

from app.migration import firestore_postgres as importer
from app.models.migration import FirestoreMigrationDocument


EXPORT_FORMAT = "campusloop.firestore-jsonl"
EXPORT_VERSION = 1


class OfflineExportError(ValueError):
    """Report an invalid offline export or malformed export line."""

    def __init__(self, code: str, line: int | None = None):
        self.code = code
        self.line = line
        suffix = f" at line {line}" if line is not None else ""
        super().__init__(f"{code}{suffix}")


@dataclass(frozen=True)
class OfflineDocument:
    """Represent a document in an offline Firestore export."""

    export: OfflineFirestore
    collection_path: str
    id: str
    fields: dict[str, Any]
    update_time: datetime | None

    @property
    def reference(self) -> OfflineDocument:
        """Perform the reference operation."""
        return self

    def to_dict(self) -> dict[str, Any]:
        """Perform the to dict operation."""
        return self.fields

    def collection(self, name: str) -> OfflineCollection:
        """Perform the collection operation."""
        return self.export.collection(f"{self.collection_path}/{self.id}/{name}")


class OfflineCollection:
    """Provide collection-level document access for an offline export."""

    def __init__(self, documents: list[OfflineDocument]):
        self._documents = documents

    def stream(self) -> list[OfflineDocument]:
        """Perform the stream operation."""
        return list(self._documents)


class OfflineFirestore:
    """Load Firestore-style collections from an offline export."""

    def __init__(
        self,
        documents: dict[str, list[OfflineDocument]],
        collection_counts: dict[str, int],
    ):
        self.documents = documents
        self.collection_counts = collection_counts

    def collection(self, name: str) -> OfflineCollection:
        """Perform the collection operation."""
        return OfflineCollection(
            sorted(self.documents.get(name, []), key=lambda document: document.id)
        )


@dataclass(frozen=True)
class OfflineExport:
    """Hold the parsed export metadata and Firestore document tree."""

    firestore: OfflineFirestore
    document_count: int
    source_sha256: str = ""
    source_file_size_bytes: int = 0


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Perform the reject duplicate json keys operation."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DUPLICATE_JSON_OBJECT_KEY")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    """Perform the reject json constant operation."""
    raise ValueError("INVALID_JSON_NUMBER")


def _parse_export_line(line: str, line_number: int) -> dict[str, Any]:
    """Parse export line."""
    try:
        value = json.loads(
            line,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_json_constant,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        message = str(exc)
        code = (
            message
            if message.startswith(("DUPLICATE_", "INVALID_JSON_"))
            else "MALFORMED_JSON"
        )
        raise OfflineExportError(code, line_number) from exc
    if not isinstance(value, dict):
        raise OfflineExportError("JSONL_ROW_MUST_BE_OBJECT", line_number)
    if _has_nonfinite_number(value):
        raise OfflineExportError("INVALID_JSON_NUMBER", line_number)
    return value


def _has_nonfinite_number(value: Any) -> bool:
    """Perform the has nonfinite number operation."""
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, dict):
        return any(_has_nonfinite_number(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_nonfinite_number(item) for item in value)
    return False


def _valid_collection_path(value: Any) -> bool:
    """Perform the valid collection path operation."""
    if (
        not isinstance(value, str)
        or not value
        or value.startswith("/")
        or value.endswith("/")
    ):
        return False
    segments = value.split("/")
    return len(segments) % 2 == 1 and all(
        segment and segment not in {".", ".."} for segment in segments
    )


def _parse_export_datetime(value: Any, line_number: int) -> datetime | None:
    """Parse export datetime."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise OfflineExportError("UPDATE_TIME_MUST_BE_ISO8601", line_number)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise OfflineExportError("INVALID_UPDATE_TIME", line_number) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _validate_field_values(value: Any, line_number: int) -> None:
    """Validate field values."""
    if isinstance(value, dict):
        if "$firestoreType" in value:
            raise OfflineExportError("UNSUPPORTED_FIRESTORE_VALUE_TYPE", line_number)
        for key, child in value.items():
            is_timestamp = (
                key.endswith(("At", "_at", "Timestamp", "_timestamp"))
                or key == "timestamp"
            )
            if is_timestamp and child is not None:
                if not isinstance(child, str):
                    raise OfflineExportError(
                        "TIMESTAMP_FIELD_MUST_BE_ISO8601", line_number
                    )
                try:
                    _parse_export_datetime(child, line_number)
                except OfflineExportError as exc:
                    raise OfflineExportError(
                        "INVALID_TIMESTAMP_FIELD", line_number
                    ) from exc
            _validate_field_values(child, line_number)
    elif isinstance(value, list):
        for child in value:
            _validate_field_values(child, line_number)
    elif value is not None and not isinstance(value, (str, bool, int, float)):
        raise OfflineExportError("UNSUPPORTED_JSON_FIELD_VALUE", line_number)


def _file_sha256(path: Path) -> tuple[str, int]:
    """Perform the file sha256 operation."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _redacted_collection_path(path: str) -> str:
    """Perform the redacted collection path operation."""
    segments = path.split("/")
    return "/".join(
        segment
        if index % 2 == 0
        else f"<{importer.redact_migration_identifier(segment)}>"
        for index, segment in enumerate(segments)
    )


def load_jsonl_export(path: str | Path) -> OfflineExport:
    """Load the versioned CampusLoop JSONL snapshot; this never opens a Firebase client."""
    export_path = Path(path)
    if export_path.is_symlink() or not export_path.is_file():
        raise OfflineExportError("EXPORT_PATH_MUST_BE_A_REGULAR_FILE")
    if export_path.suffix.lower() != ".jsonl":
        raise OfflineExportError("EXPORT_FILE_MUST_HAVE_JSONL_EXTENSION")
    try:
        source_sha256, source_file_size_bytes = _file_sha256(export_path)
    except OSError as exc:
        raise OfflineExportError("EXPORT_FILE_UNAVAILABLE") from exc

    manifest: dict[str, Any] | None = None
    documents: dict[str, list[OfflineDocument]] = defaultdict(list)
    identities: dict[tuple[str, str], int] = {}
    observed_counts: Counter[str] = Counter()
    document_total = 0
    export_ref: OfflineFirestore | None = None
    try:
        handle = export_path.open("r", encoding="utf-8-sig", newline=None)
    except OSError as exc:
        raise OfflineExportError("EXPORT_FILE_UNAVAILABLE") from exc

    line_number = 0
    try:
        with handle:
            for line_number, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                row = _parse_export_line(line, line_number)
                if manifest is None:
                    required = {
                        "record_type",
                        "format",
                        "version",
                        "complete",
                        "document_count",
                        "collection_counts",
                    }
                    if set(row) != required or row.get("record_type") != "manifest":
                        raise OfflineExportError(
                            "MANIFEST_REQUIRED_AS_FIRST_ROW", line_number
                        )
                    if (
                        row.get("format") != EXPORT_FORMAT
                        or row.get("version") != EXPORT_VERSION
                    ):
                        raise OfflineExportError(
                            "UNSUPPORTED_EXPORT_FORMAT_OR_VERSION", line_number
                        )
                    if row.get("complete") is not True:
                        raise OfflineExportError(
                            "EXPORT_NOT_MARKED_COMPLETE", line_number
                        )
                    if (
                        not isinstance(row.get("document_count"), int)
                        or isinstance(row.get("document_count"), bool)
                        or row["document_count"] < 0
                    ):
                        raise OfflineExportError(
                            "INVALID_MANIFEST_DOCUMENT_COUNT", line_number
                        )
                    counts = row.get("collection_counts")
                    if not isinstance(counts, dict):
                        raise OfflineExportError(
                            "INVALID_MANIFEST_COLLECTION_COUNTS", line_number
                        )
                    for collection, count in counts.items():
                        if (
                            not _valid_collection_path(collection)
                            or not isinstance(count, int)
                            or isinstance(count, bool)
                            or count < 0
                        ):
                            raise OfflineExportError(
                                "INVALID_MANIFEST_COLLECTION_COUNT", line_number
                            )
                    manifest = row
                    continue

                expected_keys = {"record_type", "collection", "document_id", "fields"}
                if not expected_keys.issubset(row) or not set(row).issubset(
                    expected_keys | {"update_time"}
                ):
                    raise OfflineExportError("INVALID_DOCUMENT_ROW_SHAPE", line_number)
                collection = row.get("collection")
                document_id = row.get("document_id")
                fields = row.get("fields")
                if row.get("record_type") != "document":
                    raise OfflineExportError("EXPECTED_DOCUMENT_ROW", line_number)
                if not _valid_collection_path(collection):
                    raise OfflineExportError("INVALID_COLLECTION_PATH", line_number)
                if (
                    not isinstance(document_id, str)
                    or not document_id
                    or "/" in document_id
                    or document_id in {".", ".."}
                ):
                    raise OfflineExportError("INVALID_DOCUMENT_ID", line_number)
                if not isinstance(fields, dict):
                    raise OfflineExportError(
                        "DOCUMENT_FIELDS_MUST_BE_OBJECT", line_number
                    )
                _validate_field_values(fields, line_number)
                identity = (collection, document_id)
                if identity in identities:
                    raise OfflineExportError("DUPLICATE_SOURCE_IDENTITY", line_number)
                identities[identity] = line_number
                update_time = _parse_export_datetime(
                    row.get("update_time"), line_number
                )
                if export_ref is None:
                    export_ref = OfflineFirestore({}, {})
                documents[collection].append(
                    OfflineDocument(
                        export_ref, collection, document_id, fields, update_time
                    )
                )
                observed_counts[collection] += 1
                document_total += 1
    except UnicodeDecodeError as exc:
        raise OfflineExportError("INVALID_UTF8_EXPORT", line_number or None) from exc
    except RecursionError as exc:
        raise OfflineExportError("JSON_NESTING_TOO_DEEP", line_number or None) from exc

    if manifest is None:
        raise OfflineExportError("MANIFEST_MISSING")
    if document_total != manifest["document_count"]:
        raise OfflineExportError("INCOMPLETE_EXPORT_DOCUMENT_COUNT")
    for collection in manifest["collection_counts"]:
        observed_counts.setdefault(collection, 0)
    if dict(sorted(observed_counts.items())) != dict(
        sorted(manifest["collection_counts"].items())
    ):
        raise OfflineExportError("INCOMPLETE_EXPORT_COLLECTION_COUNTS")
    if export_ref is None:
        export_ref = OfflineFirestore({}, {})
    export_ref.documents = {
        collection: sorted(items, key=lambda document: document.id)
        for collection, items in documents.items()
    }
    export_ref.collection_counts = dict(sorted(observed_counts.items()))

    if "eventRegistrations" in export_ref.documents:
        line_number = min(
            identities[("eventRegistrations", document.id)]
            for document in export_ref.documents["eventRegistrations"]
        )
        raise OfflineExportError("FLAT_EVENT_REGISTRATIONS_UNSUPPORTED", line_number)

    for collection in manifest["collection_counts"]:
        segments = collection.split("/")
        if len(segments) == 1:
            continue
        parent_collection = "/".join(segments[:-2])
        parent_identity = (parent_collection, segments[-2])
        if parent_identity not in identities:
            line_number = min(
                (
                    identities[(collection, document.id)]
                    for document in export_ref.documents.get(collection, [])
                ),
                default=None,
            )
            raise OfflineExportError("NESTED_COLLECTION_PARENT_MISSING", line_number)

    aliases_by_entity = importer.COLLECTION_ALIASES
    for aliases in aliases_by_entity.values():
        ids_by_alias: dict[str, set[str]] = {
            alias: {document.id for document in export_ref.documents.get(alias, [])}
            for alias in aliases
        }
        seen: dict[str, str] = {}
        for alias, ids in sorted(ids_by_alias.items()):
            for document_id in sorted(ids):
                previous_alias = seen.get(document_id)
                if previous_alias is not None:
                    raise OfflineExportError(
                        "AMBIGUOUS_ALIAS_SOURCE_IDENTITY",
                        identities[(alias, document_id)],
                    )
                seen[document_id] = alias

    try:
        final_sha256, final_size = _file_sha256(export_path)
    except OSError as exc:
        raise OfflineExportError("EXPORT_FILE_UNAVAILABLE") from exc
    if (source_sha256, source_file_size_bytes) != (final_sha256, final_size):
        raise OfflineExportError("EXPORT_CHANGED_DURING_VALIDATION")

    return OfflineExport(
        export_ref,
        document_total,
        source_sha256,
        source_file_size_bytes,
    )


def _collection_inventory(
    db: OfflineFirestore,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Perform the collection inventory operation."""
    mapped_collection_names = {
        collection
        for aliases in importer.COLLECTION_ALIASES.values()
        for collection in aliases
    }
    inventory: list[dict[str, Any]] = []
    unsupported_collections: list[dict[str, Any]] = []
    for collection, count in sorted(db.collection_counts.items()):
        is_nested_registration = bool(
            re.fullmatch(r"events/[^/]+/registrations", collection)
        )
        classification = (
            "MIGRATED"
            if collection in mapped_collection_names or is_nested_registration
            else importer.COLLECTION_CLASSIFICATIONS.get(collection, "UNSUPPORTED")
        )
        if collection == "lostFoundImages":
            classification = "UNSUPPORTED_DERIVED_SOURCE_COLLECTION"
        redacted_collection = _redacted_collection_path(collection)
        inventory.append(
            {
                "document_count": count,
                "classification": classification,
                "collection": redacted_collection,
            }
        )
        if classification.startswith("UNSUPPORTED"):
            docs = db.documents.get(collection, [])
            unsupported_collections.append(
                {
                    "collection": redacted_collection,
                    "document_count": count,
                    "records": [
                        {
                            "source_identity": {
                                "collection": redacted_collection,
                                "document_id_hash": importer.redact_migration_identifier(
                                    document.id
                                ),
                            },
                            "field_path": "$",
                            "category": "UNSUPPORTED_COLLECTION",
                            "source_value": "[redacted]",
                            "target_value": None,
                        }
                        for document in docs[:100]
                    ],
                }
            )
    return inventory, unsupported_collections


def validation_report(export: OfflineExport) -> dict[str, Any]:
    """Return redacted, database-free validation evidence for a parsed snapshot."""
    inventory, unsupported_collections = _collection_inventory(export.firestore)
    declared_collections = set(export.firestore.collection_counts)
    missing_inventory_entries = [
        entity
        for entity, aliases in importer.COLLECTION_ALIASES.items()
        if not declared_collections.intersection(aliases)
    ]
    has_registrations = "eventRegistrations" in declared_collections or any(
        re.fullmatch(r"events/[^/]+/registrations", collection)
        for collection in declared_collections
    )
    if not has_registrations:
        missing_inventory_entries.append("event_registrations")
    for collection in ("campus_codes", "queue_active_entries"):
        if collection not in declared_collections:
            missing_inventory_entries.append(collection)
    missing_inventory_entries.sort()

    ready = not unsupported_collections and not missing_inventory_entries
    validation_discrepancies = [
        _discrepancy_record(record)
        for collection in unsupported_collections
        for record in (
            collection["records"]
            or [
                {
                    "collection": collection["collection"],
                    "field_path": "$collection",
                    "category": "UNSUPPORTED_COLLECTION",
                    "source_value": "[redacted]",
                    "target_value": None,
                }
            ]
        )
    ]
    validation_discrepancies.extend(
        _discrepancy_record(
            {
                "collection": collection,
                "field_path": "$collection_inventory",
                "category": "MISSING_COLLECTION_INVENTORY_ENTRY",
                "source_value": "[required]",
                "target_value": None,
            }
        )
        for collection in missing_inventory_entries
    )
    return {
        "status": "VALID" if ready else "VALID_WITH_REVIEW_ITEMS",
        "ready_for_reconciliation": ready,
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "manifest_complete": True,
        "document_count": export.document_count,
        "collection_count": len(inventory),
        "source_file_size_bytes": export.source_file_size_bytes,
        "source_sha256": export.source_sha256,
        "collection_inventory": inventory,
        "missing_inventory_entries": missing_inventory_entries,
        "unsupported_collections": unsupported_collections,
        "discrepancies": sorted(
            validation_discrepancies,
            key=lambda item: (
                item.get("collection") or "",
                item.get("source_identity", {}).get("document_id_hash", ""),
                item["field_path"],
                item["category"],
            ),
        ),
        "origin_and_sanitization_verified": False,
    }


FIELD_ALIASES: dict[str, str] = {
    "address.addressLine1": "address_line1",
    "address.addressLine2": "address_line2",
    "fileId": "provider_file_id",
    "file_id": "provider_file_id",
    "fileName": "source_file_name",
    "file_name": "source_file_name",
    "filePath": "provider_file_path",
    "file_path": "provider_file_path",
    "fileSize": "file_size",
    "file_size": "file_size",
    "mimeType": "mime_type",
    "mime_type": "mime_type",
    "image_id": "source_image_id",
    "url": "source_url",
    "sourceUrl": "source_url",
    "uploadedBy": "uploaded_by_user_id",
    "uploaded_by": "uploaded_by_user_id",
    "reporterUid": "reporter_user_id",
    "reporterUserId": "reporter_user_id",
    "studentUid": "user_id",
    "userUid": "user_id",
    "userId": "user_id",
    "createdBy": "created_by_user_id",
    "createdByUid": "created_by_user_id",
    "createdByUserId": "created_by_user_id",
    "updatedBy": "updated_by_user_id",
    "updatedByUid": "updated_by_user_id",
    "reportId": "report_id",
    "claimantUid": "claimant_user_id",
    "claimantUserId": "claimant_user_id",
    "reviewerUid": "reviewer_user_id",
    "reviewerUserId": "reviewer_user_id",
    "sourceReportId": "source_report_id",
    "candidateReportId": "candidate_report_id",
    "eventId": "event_id",
    "notificationId": "notification_id",
    "deviceId": "device_id",
    "photoURL": "photo_url",
    "emailVerified": "email_verified",
    "reportType": "report_type",
    "itemTitle": "item_title",
    "lostFoundDate": "lost_found_date",
    "itemCharacteristics": "item_characteristics",
    "matchingFactors": "matching_factors",
    "similarityScore": "similarity_score",
    "confidenceScore": "confidence_score",
    "targetRoles": "target_roles",
    "startsAt": "starts_at",
    "endsAt": "ends_at",
    "registrationDeadline": "registration_deadline",
    "registeredCount": "registered_count",
    "registeredAt": "registered_at",
    "cancelledAt": "cancelled_at",
    "enabledTypes": "enabled_types",
    "pushEnabled": "push_enabled",
    "isRead": "is_read",
    "readAt": "read_at",
    "isActive": "is_active",
    "isPaused": "is_paused",
    "estimatedServiceMinutes": "estimated_service_minutes",
    "estimatedWaitMinutes": "estimated_wait_minutes",
    "serviceDurationSeconds": "service_duration_seconds",
    "queueLoadAtJoin": "queue_load_at_join",
    "estimatedServiceMinutesAtJoin": "estimated_service_minutes_at_join",
    "joinedHourUtc": "joined_hour_utc",
    "joinedDayOfWeekUtc": "joined_day_of_week_utc",
    "actualWaitSeconds": "actual_wait_seconds",
    "lastTokenNumber": "next_token",
    "activeCount": "waiting_count",
    "maxAttempts": "max_attempts",
    "nextAttemptAt": "next_attempt_at",
    "claimedAt": "claimed_at",
    "fenceToken": "fence_token",
    "lastErrorCode": "last_error_code",
    "sentAt": "sent_at",
    "providerStatus": "provider_status",
    "providerMessageId": "provider_message_id",
    "notificationType": "notification_type",
    "failureCode": "error_code",
    "errorCode": "error_code",
    "attemptedAt": "attempted_at",
    "requestId": "request_id",
    "actorUid": "actor_user_id",
    "targetUid": "entity_id",
    "campusId": "campus_id",
    "tokenHash": "token_hash",
    "token_hash": "token_hash",
}


RELATION_FIELDS: dict[str, set[str]] = {
    "users": {"campus_id"},
    "queues": {"campus_id"},
    "queue_entries": {"queue_id", "user_id"},
    "queue_counters": {"queue_id"},
    "lost_found_reports": {"campus_id", "reporter_user_id"},
    "lost_found_images": {"report_id", "uploaded_by_user_id"},
    "lost_found_claims": {
        "report_id",
        "claimant_user_id",
        "campus_id",
        "reviewer_user_id",
    },
    "lost_found_matches": {"source_report_id", "candidate_report_id"},
    "announcements": {"campus_id", "created_by_user_id", "updated_by_user_id"},
    "events": {"campus_id", "created_by_user_id"},
    "event_registrations": {"event_id", "user_id"},
    "notifications": {"user_id"},
    "notification_preferences": {"user_id"},
    "user_devices": {"user_id"},
    "notification_outbox": {"notification_id"},
    "notification_deliveries": {"outbox_id", "device_id"},
    "audit_logs": {"actor_user_id", "campus_id", "entity_id"},
    "campus_assignment_audit": {"actor_user_id", "campus_id", "entity_id"},
    "queue_audit_logs": {"actor_user_id", "campus_id", "entity_id"},
    "lost_found_audit_logs": {"actor_user_id", "campus_id", "entity_id"},
    "event_audit_logs": {"actor_user_id", "campus_id", "entity_id"},
    "announcement_audit_logs": {"actor_user_id", "campus_id", "entity_id"},
}


RELATION_TARGETS: dict[str, dict[str, str]] = {
    "users": {"campus_id": "campuses"},
    "queues": {"campus_id": "campuses"},
    "queue_entries": {"queue_id": "queues", "user_id": "users"},
    "queue_counters": {"queue_id": "queues"},
    "lost_found_reports": {
        "campus_id": "campuses",
        "reporter_user_id": "users",
    },
    "lost_found_images": {
        "report_id": "lost_found_reports",
        "uploaded_by_user_id": "users",
    },
    "lost_found_claims": {
        "report_id": "lost_found_reports",
        "claimant_user_id": "users",
        "campus_id": "campuses",
        "reviewer_user_id": "users",
    },
    "lost_found_matches": {
        "source_report_id": "lost_found_reports",
        "candidate_report_id": "lost_found_reports",
    },
    "announcements": {
        "campus_id": "campuses",
        "created_by_user_id": "users",
        "updated_by_user_id": "users",
    },
    "events": {"campus_id": "campuses", "created_by_user_id": "users"},
    "event_registrations": {"event_id": "events", "user_id": "users"},
    "notifications": {"user_id": "users"},
    "notification_preferences": {"user_id": "users"},
    "user_devices": {"user_id": "users"},
    "notification_outbox": {"notification_id": "notifications"},
    "notification_deliveries": {"device_id": "user_devices"},
    "audit_logs": {"actor_user_id": "users", "campus_id": "campuses"},
    "campus_assignment_audit": {"actor_user_id": "users", "campus_id": "campuses"},
    "queue_audit_logs": {"actor_user_id": "users", "campus_id": "campuses"},
    "lost_found_audit_logs": {"actor_user_id": "users", "campus_id": "campuses"},
    "event_audit_logs": {"actor_user_id": "users", "campus_id": "campuses"},
    "announcement_audit_logs": {"actor_user_id": "users", "campus_id": "campuses"},
}


SOURCE_VALIDATION_FIELDS: dict[str, dict[str, str]] = {
    "queue_entries": {
        "campusId": "queue_campus",
        "campus_id": "queue_campus",
    },
    "event_registrations": {
        "campusId": "event_campus",
        "campus_id": "event_campus",
    },
    "notification_outbox": {
        "userId": "notification_user",
        "userUid": "notification_user",
        "user_id": "notification_user",
    },
    "notification_deliveries": {
        "notificationId": "delivery_notification",
        "notification_id": "delivery_notification",
        "userId": "delivery_user",
        "userUid": "delivery_user",
        "user_id": "delivery_user",
    },
}


SOURCE_ONLY_FIELDS: dict[str, dict[str, str]] = {
    "users": {
        "passwordHash": "AUTH_PASSWORD_RECOVERY_REQUIRED",
        "password_hash": "AUTH_PASSWORD_RECOVERY_REQUIRED",
    },
    "queue_counters": {
        "activeCount": "QUEUE_ACTIVE_COUNT_REBUILT_FROM_ENTRIES",
        "lastTokenNumber": "QUEUE_LAST_TOKEN_RECONCILED_WITH_ENTRIES",
    },
    "lost_found_reports": {
        "images": "LOST_FOUND_IMAGE_METADATA_DERIVED",
    },
    "events": {
        "registeredCount": "EVENT_REGISTERED_COUNT_REBUILT_FROM_REGISTRATIONS",
    },
    "user_devices": {
        "encryptedToken": "DEVICE_TOKEN_DECRYPTED_AND_REENCRYPTED",
        "encrypted_token": "DEVICE_TOKEN_DECRYPTED_AND_REENCRYPTED",
    },
    "notification_outbox": {
        "claimToken": "SOURCE_CLAIM_TOKEN_NOT_TRANSFERRED",
        "claim_token": "SOURCE_CLAIM_TOKEN_NOT_TRANSFERRED",
        "claimedBy": "SOURCE_OUTBOX_CLAIM_NOT_TRANSFERRED",
        "claimed_by": "SOURCE_OUTBOX_CLAIM_NOT_TRANSFERRED",
    },
}


REQUIRED_SOURCE_FIELDS: dict[str, tuple[tuple[str, ...], ...]] = {
    "campuses": (
        ("name",),
        ("code",),
        ("address.addressLine1", "address.address_line1"),
        ("address.city",),
        ("address.state",),
        ("address.postalCode", "address.postal_code"),
        ("address.country",),
    ),
    "users": (("email",), ("role",), ("status",)),
    "queues": (("campusId", "campus_id"), ("name",)),
    "queue_entries": (
        ("queueId", "queue_id"),
        ("studentUid", "userUid", "userId", "user_id"),
        ("tokenNumber", "token_number"),
        ("joinedAt", "joined_at"),
    ),
    "lost_found_reports": (
        ("campusId", "campus_id"),
        ("reporterUid", "reporterUserId", "reporter_user_id"),
        ("itemTitle", "item_title"),
        ("description",),
        ("location",),
        ("lostFoundDate", "lost_found_date"),
    ),
    "lost_found_claims": (
        ("reportId", "report_id"),
        ("claimantUid", "claimantUserId", "claimant_user_id"),
        ("campusId", "campus_id"),
        ("message",),
    ),
    "lost_found_matches": (
        ("sourceReportId", "source_report_id"),
        ("candidateReportId", "candidate_report_id"),
        ("similarityScore", "similarity_score"),
        ("confidenceScore", "confidence_score"),
    ),
    "lost_found_images": (
        ("file_id", "fileId"),
        ("mime_type", "mimeType"),
        ("file_size", "fileSize"),
    ),
    "announcements": (
        ("campusId", "campus_id"),
        ("createdBy", "createdByUid", "createdByUserId", "created_by_user_id"),
        ("title",),
        ("body", "message"),
    ),
    "events": (
        ("campusId", "campus_id"),
        ("createdBy", "createdByUid", "createdByUserId", "created_by_user_id"),
        ("title",),
        ("startsAt", "starts_at"),
        ("endsAt", "ends_at"),
    ),
    "event_registrations": (("registeredAt", "registered_at"),),
    "notifications": (("title",),),
    "notification_preferences": (("updatedAt", "updated_at"),),
    "notification_outbox": (("notificationId", "notification_id"),),
    "notification_deliveries": (
        ("notificationId", "notification_id"),
        ("deviceId", "device_id"),
        ("status",),
        ("attemptedAt", "attempted_at"),
    ),
    "audit_logs": (
        ("targetUid", "target_uid"),
        ("action",),
        ("createdAt", "created_at"),
    ),
    "campus_assignment_audit": (
        ("targetUid", "target_uid"),
        ("action",),
        ("createdAt", "created_at"),
    ),
    "queue_audit_logs": (
        ("queueId", "queue_id"),
        ("action",),
        ("createdAt", "created_at"),
    ),
    "lost_found_audit_logs": (
        ("reportId", "report_id", "claimId", "claim_id"),
        ("action",),
        ("createdAt", "created_at"),
    ),
    "event_audit_logs": (
        ("eventId", "event_id"),
        ("action",),
        ("createdAt", "created_at"),
    ),
    "announcement_audit_logs": (
        ("announcementId", "announcement_id"),
        ("action",),
        ("createdAt", "created_at"),
    ),
}


TARGET_SYSTEM_FIELDS: dict[str, set[str]] = {
    "campuses": {"id", "is_active"},
    "users": {
        "id",
        "legacy_firebase_uid",
        "password_hash",
        "campus_id",
        "email_verified",
    },
    "queues": {
        "id",
        "campus_id",
        "estimated_service_minutes",
        "is_active",
        "is_paused",
    },
    "queue_entries": {
        "id",
        "queue_id",
        "user_id",
        "estimated_wait_minutes",
        "prediction_source",
        "service_duration_seconds",
        "queue_load_at_join",
        "estimated_service_minutes_at_join",
        "joined_hour_utc",
        "joined_day_of_week_utc",
        "actual_wait_seconds",
    },
    "queue_counters": {
        "queue_id",
        "next_token",
        "waiting_count",
        "serving_count",
        "version",
    },
    "lost_found_reports": {
        "id",
        "campus_id",
        "reporter_user_id",
        "report_type",
        "category",
        "item_characteristics",
        "status",
    },
    "lost_found_images": {
        "id",
        "report_id",
        "uploaded_by_user_id",
        "created_at",
        "updated_at",
    },
    "lost_found_claims": {
        "id",
        "report_id",
        "claimant_user_id",
        "campus_id",
        "reviewer_user_id",
        "evidence",
        "status",
        "review_note",
        "reviewed_at",
    },
    "lost_found_matches": {"id", "source_report_id", "candidate_report_id"},
    "announcements": {
        "id",
        "campus_id",
        "created_by_user_id",
        "updated_by_user_id",
        "category",
        "priority",
        "target_roles",
        "status",
        "published_at",
        "expires_at",
    },
    "events": {
        "id",
        "campus_id",
        "created_by_user_id",
        "registered_count",
        "description",
        "category",
        "location",
        "registration_deadline",
        "capacity",
        "target_roles",
        "status",
    },
    "event_registrations": {"id", "event_id", "user_id", "cancelled_at"},
    "notifications": {
        "id",
        "user_id",
        "event_key",
        "type",
        "body",
        "data",
        "is_read",
        "read_at",
    },
    "notification_preferences": {"id", "user_id", "push_enabled", "enabled_types"},
    "user_devices": {
        "id",
        "user_id",
        "token_hash",
        "encrypted_token",
        "platform",
        "is_active",
        "last_seen_at",
    },
    "notification_outbox": {
        "id",
        "notification_id",
        "claimed_at",
        "claimed_by",
        "status",
        "attempts",
        "max_attempts",
        "next_attempt_at",
        "fence_token",
        "last_error_code",
        "sent_at",
    },
    "notification_deliveries": {
        "id",
        "outbox_id",
        "device_id",
        "provider_status",
        "provider_message_id",
        "notification_type",
        "error_code",
    },
    "audit_logs": {"id", "source_collection", "source_document_id", "entity_type"},
    "campus_assignment_audit": {
        "id",
        "source_collection",
        "source_document_id",
        "entity_type",
    },
    "queue_audit_logs": {
        "id",
        "source_collection",
        "source_document_id",
        "entity_type",
    },
    "lost_found_audit_logs": {
        "id",
        "source_collection",
        "source_document_id",
        "entity_type",
    },
    "event_audit_logs": {
        "id",
        "source_collection",
        "source_document_id",
        "entity_type",
    },
    "announcement_audit_logs": {
        "id",
        "source_collection",
        "source_document_id",
        "entity_type",
    },
}
for _entity_name, _fields in TARGET_SYSTEM_FIELDS.items():
    _fields.update({"created_at", "updated_at"})
    if _entity_name in importer.AUDIT_LOG_ENTITIES:
        _fields.add("details")


TRANSFORMATION_POLICY = {
    "CREATED_AT_DERIVED_FROM_SOURCE": {
        "status": "accepted_if_values_match",
        "description": "created_at falls back to the source joined or registered timestamp.",
    },
    "UPDATED_AT_DERIVED_FROM_SOURCE": {
        "status": "accepted_if_values_match",
        "description": "updated_at falls back to a source lifecycle timestamp.",
    },
    "CREATED_AT_DERIVED_FROM_UPDATED_AT": {
        "status": "accepted_if_values_match",
        "description": "created_at falls back to source updatedAt when createdAt is absent.",
    },
    "CREATED_AT_RETAINED_FROM_EXISTING_TARGET": {
        "status": "manual_review",
        "description": (
            "An existing target created_at value was retained "
            "because the source omitted it."
        ),
    },
    "UPDATED_AT_RETAINED_FROM_EXISTING_TARGET": {
        "status": "manual_review",
        "description": (
            "An existing target updated_at value was retained "
            "because the source omitted it."
        ),
    },
    "UPDATED_AT_DERIVED_FROM_CREATED_AT": {
        "status": "accepted_if_values_match",
        "description": "updated_at falls back to the resolved created_at value.",
    },
    "AUDIT_UPDATED_AT_DERIVED_FROM_CREATED_AT": {
        "status": "accepted_if_values_match",
        "description": (
            "Audit updated_at falls back to source createdAt "
            "when no update timestamp exists."
        ),
    },
    "NEXT_ATTEMPT_AT_DERIVED_FROM_CREATED_AT": {
        "status": "accepted_if_values_match",
        "description": "The notification outbox retry time falls back to created_at.",
    },
    "COUNTER_DERIVED_FROM_QUEUE_ENTRIES": {
        "status": "accepted_if_counts_match",
        "description": "Queue counter state is rebuilt from migrated queue entries.",
    },
    "ACTIVE_COUNT_REBUILT_FROM_QUEUE_ENTRIES": {
        "status": "accepted_if_counts_match",
        "description": "The active queue count is derived from queue-entry states.",
    },
    "LAST_TOKEN_ADVANCED_TO_PRESERVE_QUEUE_ORDER": {
        "status": "manual_review",
        "description": "The next token advances beyond the largest observed token to avoid reuse.",
    },
    "REGISTERED_COUNT_REBUILT_FROM_REGISTRATIONS": {
        "status": "accepted_if_counts_match",
        "description": "Event registered_count is rebuilt from active registrations.",
    },
    "JOINED_HOUR_DERIVED_FROM_JOINED_AT": {
        "status": "accepted_if_values_match",
        "description": "The UTC join hour is derived from joined_at.",
    },
    "JOINED_WEEKDAY_DERIVED_FROM_JOINED_AT": {
        "status": "accepted_if_values_match",
        "description": "The UTC weekday is derived from joined_at.",
    },
    "IMAGE_TIMESTAMP_DERIVED_FROM_REPORT": {
        "status": "accepted_if_values_match",
        "description": "Missing image upload time falls back to the parent report creation time.",
    },
    "READ_STATE_PRESERVED_WITHOUT_READ_AT": {
        "status": "manual_review",
        "description": "A read notification has no source read timestamp to preserve.",
    },
    "PLAINTEXT_DEVICE_TOKEN_ENCRYPTED": {
        "status": "accepted_if_hash_matches",
        "description": "A source device token is hashed and encrypted before storage.",
    },
    "DEVICE_TOKEN_DECRYPTED_AND_REENCRYPTED": {
        "status": "manual_review",
        "description": "An encrypted source device token was re-encrypted with the target key.",
    },
    "IMAGE_URL_QUERY_AND_FRAGMENT_REMOVED": {
        "status": "accepted_if_sanitized_values_match",
        "description": "Image URL query and fragment components are discarded.",
    },
    "AUDIT_ENTITY_REFERENCE_PRESERVED_UNRESOLVED": {
        "status": "manual_review",
        "description": "An unresolved audit entity ID is retained in the audit payload.",
    },
    "AUDIT_ACTOR_REFERENCE_PRESERVED_UNRESOLVED": {
        "status": "manual_review",
        "description": "An unresolved audit actor ID is retained in the audit payload.",
    },
    "AUDIT_CAMPUS_REFERENCE_PRESERVED_UNRESOLVED": {
        "status": "manual_review",
        "description": "An unresolved audit campus ID is retained in the audit payload.",
    },
    "FIRESTORE_DOCUMENT_ID_TO_UUID_LEDGER": {
        "status": "accepted_if_ledger_matches",
        "description": (
            "Firestore identity is mapped through the migration ledger "
            "to a PostgreSQL UUID."
        ),
    },
    "PHOTO_URL_ALIAS": {
        "status": "accepted_if_values_match",
        "description": "photoURL/photoUrl/photo_url map to users.photo_url.",
    },
    "SIGNED_URL_QUERY_FRAGMENT_REMOVED": {
        "status": "accepted_if_sanitized_values_match",
        "description": (
            "Image URL query and fragment components are discarded "
            "to avoid retaining signed credentials."
        ),
    },
    "PROCESSING_OUTBOX_REQUEUED_FOR_POSTGRES": {
        "status": "manual_cutover_approval",
        "description": "PROCESSING becomes unclaimed PENDING; delivery is at-least-once.",
    },
    "STALE_OUTBOX_CLAIM_METADATA_CLEARED": {
        "status": "manual_cutover_approval",
        "description": (
            "Stale PENDING claim metadata is cleared so a worker "
            "can safely reclaim the item."
        ),
    },
    "SOURCE_CLAIM_TOKEN_NOT_TRANSFERRED": {
        "status": "accepted_secret_exclusion",
        "description": "Firestore claim tokens are not copied to the target or report.",
    },
    "AUTH_PASSWORD_RECOVERY_REQUIRED": {
        "status": "user_action_required",
        "description": (
            "Firebase Auth password hashes are not imported; "
            "users must complete Auth-v2 recovery."
        ),
    },
    "CAMPUS_ASSIGNMENT_HISTORY_AS_AUDIT": {
        "status": "manual_semantic_approval",
        "description": (
            "Assignment history is retained in AuditLog, "
            "not materialized as historical CampusAssignment rows."
        ),
    },
    "AUDIT_SOURCE_IDENTITY_PRESERVED": {
        "status": "accepted_if_values_match",
        "description": "Audit source collection and document ID are retained on the audit row.",
    },
    "TIMESTAMP_NORMALIZED_TO_UTC": {
        "status": "accepted_if_instants_match",
        "description": (
            "Offset timestamps normalize to UTC; "
            "naive timestamps are interpreted as UTC."
        ),
    },
    "EMAIL_NORMALIZED": {
        "status": "accepted_if_values_match",
        "description": "Email addresses are trimmed and lowercased by the importer.",
    },
    "WHITESPACE_NORMALIZED": {
        "status": "accepted_if_values_match",
        "description": "Selected required text fields are trimmed by the importer.",
    },
    "ROLE_CASE_NORMALIZED": {
        "status": "accepted_if_values_match",
        "description": "Role targets are normalized to uppercase values.",
    },
    "DEVICE_TOKEN_HASHED_AND_ENCRYPTED": {
        "status": "accepted_if_hash_matches",
        "description": "Device token is compared by SHA-256 hash and is never emitted in a report.",
    },
    "LEGACY_FCM_PROVIDER_DEFAULTED": {
        "status": "accepted_if_source_is_legacy_firebase_token",
        "description": "A legacy Firebase device token without a provider is imported as FCM.",
    },
}


_SENSITIVE_PATH = re.compile(
    r"(password|token|secret|credential|email|phone|name|message|"
    r"body|description|url|details|evidence)",
    re.IGNORECASE,
)
_SAFE_ENUM_PATH = re.compile(
    r"(?:^|[._])(role|status|type|category|priority|platform|action|entity_type|"
    r"notification_type|provider_status|report_type)$",
    re.IGNORECASE,
)
_SAFE_ENUM = re.compile(r"^[A-Z][A-Z0-9_.-]{0,39}$")
_KNOWN_LEDGER_TRANSFORMATIONS = {
    "CREATED_AT_DERIVED_FROM_SOURCE",
    "UPDATED_AT_DERIVED_FROM_SOURCE",
    "CREATED_AT_RETAINED_FROM_EXISTING_TARGET",
    "UPDATED_AT_RETAINED_FROM_EXISTING_TARGET",
    "UPDATED_AT_DERIVED_FROM_CREATED_AT",
    "COUNTER_DERIVED_FROM_QUEUE_ENTRIES",
    "PROCESSING_OUTBOX_REQUEUED_FOR_POSTGRES",
    "STALE_OUTBOX_CLAIM_METADATA_CLEARED",
    "SOURCE_CLAIM_TOKEN_NOT_TRANSFERRED",
    "PLAINTEXT_DEVICE_TOKEN_ENCRYPTED",
    "DEVICE_TOKEN_DECRYPTED_AND_REENCRYPTED",
    "IMAGE_URL_QUERY_AND_FRAGMENT_REMOVED",
    "JOINED_HOUR_DERIVED_FROM_JOINED_AT",
    "JOINED_WEEKDAY_DERIVED_FROM_JOINED_AT",
    "ACTIVE_COUNT_REBUILT_FROM_QUEUE_ENTRIES",
    "LAST_TOKEN_ADVANCED_TO_PRESERVE_QUEUE_ORDER",
    "REGISTERED_COUNT_REBUILT_FROM_REGISTRATIONS",
    "AUDIT_UPDATED_AT_DERIVED_FROM_CREATED_AT",
    "AUDIT_ENTITY_REFERENCE_PRESERVED_UNRESOLVED",
    "AUDIT_ACTOR_REFERENCE_PRESERVED_UNRESOLVED",
    "AUDIT_CAMPUS_REFERENCE_PRESERVED_UNRESOLVED",
    "CREATED_AT_DERIVED_FROM_UPDATED_AT",
    "NEXT_ATTEMPT_AT_DERIVED_FROM_CREATED_AT",
    "READ_STATE_PRESERVED_WITHOUT_READ_AT",
    "IMAGE_TIMESTAMP_DERIVED_FROM_REPORT",
}


def _snake_case(value: str) -> str:
    """Perform the snake case operation."""
    value = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", value)
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    return value.lower()


def _flatten_fields(data: dict[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    """Perform the flatten fields operation."""
    flattened: list[tuple[str, Any]] = []
    for key, value in sorted(data.items()):
        if key.startswith("__"):
            continue
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict) and path == "address":
            flattened.extend(_flatten_fields(value, path))
        else:
            flattened.append((path, value))
    return flattened


def _field_value(data: dict[str, Any], path: str) -> Any:
    """Perform the field value operation."""
    value: Any = data
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _display_value(path: str, value: Any) -> Any:
    """Perform the display value operation."""
    if _SENSITIVE_PATH.search(path):
        return "[redacted]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if (
        isinstance(value, str)
        and _SAFE_ENUM_PATH.search(path)
        and _SAFE_ENUM.fullmatch(value)
    ):
        return value
    return "[redacted]"


def _plain(value: Any) -> Any:
    """Perform the plain operation."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        normalized = (
            value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
        )
        return normalized.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _normalized_pair(
    entity: str,
    source_path: str,
    target_field: str,
    source_value: Any,
    target_value: Any,
) -> tuple[Any, Any, list[str]]:
    """Perform the normalized pair operation."""
    transforms: list[str] = []
    target_enum = isinstance(target_value, Enum)
    target_plain = _plain(target_value)
    expected = source_value
    if target_enum and isinstance(expected, str):
        expected = expected.upper()
    if (
        target_field == "status"
        and entity == "notification_outbox"
        and expected == "PROCESSING"
    ):
        expected = "PENDING"
        transforms.append("PROCESSING_OUTBOX_REQUEUED_FOR_POSTGRES")
    if target_field == "email" and isinstance(expected, str):
        normalized = expected.strip().lower()
        if normalized != expected:
            transforms.append("EMAIL_NORMALIZED")
        expected = normalized
    if target_field in {
        "name",
        "code",
        "address_line1",
        "address_line2",
        "city",
        "state",
        "postal_code",
        "country",
        "item_title",
        "description",
        "location",
        "message",
        "title",
    } and isinstance(expected, str):
        normalized = expected.strip()
        if normalized != expected:
            transforms.append("WHITESPACE_NORMALIZED")
        expected = normalized
    if target_field == "target_roles" and isinstance(expected, list):
        normalized = [str(role).upper() for role in expected]
        if normalized != expected:
            transforms.append("ROLE_CASE_NORMALIZED")
        expected = normalized
    if target_field == "source_url" and isinstance(expected, str):
        parsed = urlsplit(expected)
        if parsed.query or parsed.fragment:
            expected = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
            transforms.append("IMAGE_URL_QUERY_AND_FRAGMENT_REMOVED")
    if isinstance(target_value, datetime):
        try:
            parsed_source = importer.parse_migration_datetime(
                source_value,
                source_path,
            )
        except importer.MigrationRecordError:
            return source_value, target_plain, transforms
        if parsed_source != target_value.astimezone(timezone.utc):
            return parsed_source.isoformat(), target_plain, transforms
        if isinstance(source_value, str) and source_value != parsed_source.isoformat():
            transforms.append("TIMESTAMP_NORMALIZED_TO_UTC")
        expected = parsed_source.isoformat()
        target_plain = target_value.astimezone(timezone.utc).isoformat()
    elif isinstance(target_value, date) and not isinstance(target_value, datetime):
        try:
            expected = date.fromisoformat(str(expected))
        except ValueError:
            return source_value, target_plain, transforms
        target_plain = target_value
        expected = expected.isoformat()
        target_plain = target_plain.isoformat()
    else:
        expected = _plain(expected)
    return expected, target_plain, transforms


def _field_alias(path: str) -> str:
    """Perform the field alias operation."""
    return FIELD_ALIASES.get(path, _snake_case(path.rsplit(".", 1)[-1]))


def _source_identity(record: importer.SourceRecord) -> dict[str, str]:
    """Perform the source identity operation."""
    return {
        "collection": record.source_collection,
        "document_id_hash": importer.redact_migration_identifier(record.document_id),
    }


def _mismatch(
    record: importer.SourceRecord,
    field_path: str,
    category: str,
    source_value: Any = None,
    target_value: Any = None,
    target_path: str | None = None,
) -> dict[str, Any]:
    """Perform the mismatch operation."""
    return {
        "source_identity": _source_identity(record),
        "field_path": field_path,
        "target_path": target_path or field_path,
        "category": category,
        "source_value": _display_value(field_path, source_value),
        "target_value": _display_value(target_path or field_path, target_value),
    }


def _reference_mismatch(
    record: importer.SourceRecord,
    field_path: str,
    target_path: str,
    category: str,
    source_id: Any,
    target_id: Any,
) -> dict[str, Any]:
    """Perform the reference mismatch operation."""
    return {
        "source_identity": _source_identity(record),
        "field_path": field_path,
        "target_path": target_path,
        "category": category,
        "source_value_hash": (
            importer.redact_migration_identifier(str(source_id))
            if source_id is not None
            else None
        ),
        "target_value_hash": (
            importer.redact_migration_identifier(str(target_id))
            if target_id is not None
            else None
        ),
    }


def _discrepancy_record(item: dict[str, Any]) -> dict[str, Any]:
    """Perform the discrepancy record operation."""
    result = dict(item)
    identity = item.get("source_identity", {})
    category = item.get("category", "UNCLASSIFIED_DISCREPANCY")
    result.setdefault("collection", identity.get("collection", item.get("collection")))
    result.setdefault("field_path", "$")
    result.setdefault("intentional", False)
    result.setdefault("manual_intervention_required", True)
    if "source_value" in item:
        expected = item["source_value"]
    elif "source_value_hash" in item:
        expected = item["source_value_hash"]
    elif category == "MISSING_TARGET_RECORD":
        expected = "[source record exists]"
    elif category == "MISSING_REQUIRED_FIELD":
        expected = "[required source field]"
    elif category == "MISSING_COLLECTION_INVENTORY_ENTRY":
        expected = "[collection inventory entry required]"
    else:
        expected = None
    if "target_value" in item:
        actual = item["target_value"]
    elif "target_value_hash" in item:
        actual = item["target_value_hash"]
    elif category == "MISSING_SOURCE_RECORD":
        actual = "[target record exists]"
    else:
        actual = None
    result.setdefault("expected_value", expected)
    result.setdefault("actual_value", actual)
    return result


def _append_summary_discrepancies(
    report: dict[str, Any],
    discrepancies: list[dict[str, Any]],
) -> None:
    """Perform the append summary discrepancies operation."""
    for group_name in ("entities", "derived_collections"):
        for collection, summary in report.get(group_name, {}).items():
            details = summary.get("details", {})
            for target_hash in details.get("unexpected_target_id_hashes", []):
                discrepancies.append(
                    _discrepancy_record(
                        {
                            "collection": collection,
                            "target_identity": {"document_id_hash": target_hash},
                            "field_path": "$record",
                            "category": "UNEXPECTED_TARGET_RECORD",
                            "source_value": None,
                            "target_value": "[redacted]",
                        }
                    )
                )
            for duplicate in details.get("duplicates", []):
                reason = duplicate.get("reason", "")
                discrepancies.append(
                    _discrepancy_record(
                        {
                            "source_identity": {
                                "collection": collection,
                                "document_id_hash": duplicate.get("record_id_hash"),
                            },
                            "field_path": "$record",
                            "category": (
                                "DUPLICATE_SOURCE_RECORD"
                                if reason.startswith("DUPLICATE")
                                else "INVALID_SOURCE_RECORD"
                            ),
                            "source_value": "[redacted]",
                            "target_value": None,
                        }
                    )
                )
            for mismatch in details.get("mismatches", []):
                identity = {
                    "collection": collection,
                    "document_id_hash": mismatch.get("record_id_hash"),
                }
                relationship_fields = mismatch.get("relationship_fields", [])
                timestamp_fields = mismatch.get("timestamp_or_read_state_fields", [])
                for field_path in relationship_fields:
                    discrepancies.append(
                        _discrepancy_record(
                            {
                                "source_identity": identity,
                                "field_path": field_path,
                                "category": "RELATIONSHIP_MISMATCH",
                                "source_value": "[redacted]",
                                "target_value": "[redacted]",
                            }
                        )
                    )
                for field_path in timestamp_fields:
                    discrepancies.append(
                        _discrepancy_record(
                            {
                                "source_identity": identity,
                                "field_path": field_path,
                                "category": "TIMESTAMP_MISMATCH",
                                "source_value": "[redacted]",
                                "target_value": "[redacted]",
                            }
                        )
                    )
                if not relationship_fields and not timestamp_fields:
                    discrepancies.append(
                        _discrepancy_record(
                            {
                                "source_identity": identity,
                                "field_path": "$record",
                                "category": "RECORD_DATA_MISMATCH",
                                "source_value": "[redacted]",
                                "target_value": "[redacted]",
                            }
                        )
                    )


async def reconcile_jsonl_export(session: Any, export: OfflineExport) -> dict[str, Any]:
    """Run the existing read-only reconciliation plus redacted field comparisons."""
    db = export.firestore
    report = await importer.reconcile_firestore(session, db)
    report.pop("generated_at", None)
    target_alembic_revision = await session.scalar(
        text("SELECT version_num FROM alembic_version")
    )
    records_by_entity = importer.source_records(db)
    ledgers = list(await session.scalars(select(FirestoreMigrationDocument)))
    ledger_by_key = {
        (entry.source_collection, entry.source_document_id): entry for entry in ledgers
    }

    def source_ledger_entry(
        entity_name: str, source_id: Any
    ) -> FirestoreMigrationDocument | None:
        """Perform the source ledger entry operation."""
        if source_id is None:
            return None
        collection_names = importer.ENTITY_LEDGER_COLLECTIONS.get(
            entity_name,
            importer.COLLECTION_ALIASES.get(entity_name, (entity_name,)),
        )
        for collection_name in collection_names:
            entry = ledger_by_key.get((collection_name, str(source_id)))
            if entry is not None:
                return entry
        return None

    field_mismatches: list[dict[str, Any]] = []
    missing_target_records: list[dict[str, str]] = []
    missing_source_records: list[dict[str, str]] = []
    missing_required_fields: list[dict[str, Any]] = []
    unsupported_fields: list[dict[str, Any]] = []
    intentional_transformations: list[dict[str, Any]] = []
    identity_keys: set[tuple[str, str]] = set()

    inventory, unsupported_collections = _collection_inventory(db)
    mapped_collection_names = {
        collection
        for aliases in importer.COLLECTION_ALIASES.values()
        for collection in aliases
    }

    for entity, records in records_by_entity.items():
        model = importer.ENTITY_MODELS[entity]
        attr_names = {attribute.key for attribute in model.__mapper__.column_attrs}
        relationship_fields = RELATION_FIELDS.get(entity, set())
        exempt_target_fields = TARGET_SYSTEM_FIELDS.get(entity, {"id"})
        for record in records:
            identity = (record.source_collection, record.document_id)
            identity_keys.add(identity)
            for source_paths in REQUIRED_SOURCE_FIELDS.get(entity, ()):
                source_value = next(
                    (
                        _field_value(record.data, source_path)
                        for source_path in source_paths
                        if _field_value(record.data, source_path) not in (None, "")
                    ),
                    None,
                )
                if source_value is None:
                    missing_required_fields.append(
                        {
                            "source_identity": _source_identity(record),
                            "field_path": source_paths[0],
                            "category": "MISSING_REQUIRED_FIELD",
                        }
                    )
            entry = ledger_by_key.get(identity)
            if entry is None or entry.status != "MIGRATED":
                missing_target_records.append(
                    {
                        **_source_identity(record),
                        "category": "MISSING_TARGET_RECORD",
                        "reason": (
                            record.error_code
                            or (
                                entry.error_message
                                if entry and entry.error_message
                                else "MISSING_MIGRATED_TARGET"
                            )
                        ),
                    }
                )
                continue
            if record.error_code:
                missing_target_records.append(
                    {
                        **_source_identity(record),
                        "category": "MISSING_TARGET_RECORD",
                        "reason": record.error_code,
                    }
                )
                continue
            target = await importer.get_migration_target(session, entry, model)
            if target is None:
                missing_target_records.append(
                    {
                        **_source_identity(record),
                        "category": "MISSING_TARGET_RECORD",
                        "reason": "MISSING_MIGRATED_TARGET",
                    }
                )
                continue

            if entry.target_id:
                intentional_transformations.append(
                    {
                        "source_identity": _source_identity(record),
                        "rule_id": "FIRESTORE_DOCUMENT_ID_TO_UUID_LEDGER",
                        "status": TRANSFORMATION_POLICY[
                            "FIRESTORE_DOCUMENT_ID_TO_UUID_LEDGER"
                        ]["status"],
                    }
                )
            if entity == "users":
                if getattr(target, "legacy_firebase_uid", None) != record.document_id:
                    field_mismatches.append(
                        _mismatch(
                            record,
                            "document_id",
                            "SOURCE_ID_MAPPING_MISMATCH",
                            record.document_id,
                            target.legacy_firebase_uid,
                            "legacy_firebase_uid",
                        )
                    )
                if getattr(target, "password_hash", None) is None:
                    intentional_transformations.append(
                        {
                            "source_identity": _source_identity(record),
                            "rule_id": "AUTH_PASSWORD_RECOVERY_REQUIRED",
                            "status": TRANSFORMATION_POLICY[
                                "AUTH_PASSWORD_RECOVERY_REQUIRED"
                            ]["status"],
                        }
                    )
            if entity == "campus_assignment_audit":
                intentional_transformations.append(
                    {
                        "source_identity": _source_identity(record),
                        "rule_id": "CAMPUS_ASSIGNMENT_HISTORY_AS_AUDIT",
                        "status": TRANSFORMATION_POLICY[
                            "CAMPUS_ASSIGNMENT_HISTORY_AS_AUDIT"
                        ]["status"],
                    }
                )
            if entity in importer.AUDIT_LOG_ENTITIES:
                if (
                    target.source_collection != record.source_collection
                    or target.source_document_id != record.document_id
                ):
                    field_mismatches.append(
                        _mismatch(
                            record,
                            "source_identity",
                            "AUDIT_SOURCE_IDENTITY_MISMATCH",
                            f"{record.source_collection}/{record.document_id}",
                            f"{target.source_collection}/{target.source_document_id}",
                        )
                    )
                else:
                    intentional_transformations.append(
                        {
                            "source_identity": _source_identity(record),
                            "rule_id": "AUDIT_SOURCE_IDENTITY_PRESERVED",
                            "status": TRANSFORMATION_POLICY[
                                "AUDIT_SOURCE_IDENTITY_PRESERVED"
                            ]["status"],
                        }
                    )

            source_fields = _flatten_fields(record.data)
            used_target_fields: set[str] = set()
            source_aliases: dict[str, list[tuple[str, Any]]] = defaultdict(list)
            source_relationships: dict[str, list[tuple[str, Any]]] = defaultdict(list)
            source_validation_values: dict[str, list[tuple[str, Any]]] = defaultdict(
                list
            )
            for source_path, value in source_fields:
                if entity == "user_devices" and source_path == "token":
                    expected_hash = hashlib.sha256(
                        str(value).strip().encode("utf-8")
                    ).hexdigest()
                    actual_hash = getattr(target, "token_hash", None)
                    if expected_hash != actual_hash:
                        field_mismatches.append(
                            _mismatch(
                                record,
                                source_path,
                                "VALUE_MISMATCH",
                                value,
                                actual_hash,
                                "token_hash",
                            )
                        )
                    else:
                        intentional_transformations.append(
                            {
                                "source_identity": _source_identity(record),
                                "field_path": source_path,
                                "rule_id": "DEVICE_TOKEN_HASHED_AND_ENCRYPTED",
                                "status": TRANSFORMATION_POLICY[
                                    "DEVICE_TOKEN_HASHED_AND_ENCRYPTED"
                                ]["status"],
                            }
                        )
                    continue
                if source_path in SOURCE_ONLY_FIELDS.get(entity, {}):
                    rule_id = SOURCE_ONLY_FIELDS[entity][source_path]
                    status = (
                        TRANSFORMATION_POLICY[rule_id]["status"]
                        if rule_id in TRANSFORMATION_POLICY
                        else "manual_review"
                    )
                    intentional_transformations.append(
                        {
                            "source_identity": _source_identity(record),
                            "field_path": source_path,
                            "rule_id": rule_id,
                            "status": status,
                        }
                    )
                    continue
                validation_rule = SOURCE_VALIDATION_FIELDS.get(entity, {}).get(
                    source_path
                )
                if validation_rule:
                    source_validation_values[validation_rule].append(
                        (source_path, value)
                    )
                    continue
                if (
                    entity == "notification_outbox"
                    and source_path in {"claimedAt", "claimed_at"}
                    and (
                        str(record.data.get("status", "")).upper() == "PROCESSING"
                        or (
                            str(record.data.get("status", "PENDING")).upper()
                            == "PENDING"
                            and (
                                record.data.get("claimToken")
                                or record.data.get("claim_token")
                                or record.data.get("claimedAt")
                                or record.data.get("claimed_at")
                            )
                        )
                    )
                ):
                    rule_id = (
                        "PROCESSING_OUTBOX_REQUEUED_FOR_POSTGRES"
                        if str(record.data.get("status", "")).upper() == "PROCESSING"
                        else "STALE_OUTBOX_CLAIM_METADATA_CLEARED"
                    )
                    intentional_transformations.append(
                        {
                            "source_identity": _source_identity(record),
                            "field_path": source_path,
                            "rule_id": rule_id,
                            "status": TRANSFORMATION_POLICY[rule_id]["status"],
                        }
                    )
                    continue
                if entity in importer.AUDIT_LOG_ENTITIES:
                    audit_target_field = _field_alias(source_path)
                    if audit_target_field in {"actor_user_id", "campus_id"}:
                        source_relationships[audit_target_field].append(
                            (source_path, value)
                        )
                    elif audit_target_field in {
                        "action",
                        "request_id",
                        "created_at",
                        "updated_at",
                    }:
                        if value is not None:
                            source_aliases[audit_target_field].append(
                                (source_path, value)
                            )
                    expected = _field_value(target.details or {}, source_path)
                    if _plain(value) != _plain(expected):
                        field_mismatches.append(
                            _mismatch(
                                record,
                                source_path,
                                "VALUE_MISMATCH",
                                value,
                                expected,
                                f"details.{source_path}",
                            )
                        )
                    continue
                target_field = _field_alias(source_path)
                if target_field not in attr_names:
                    unsupported_fields.append(
                        _mismatch(
                            record,
                            source_path,
                            "UNSUPPORTED_SOURCE_FIELD",
                            value,
                            None,
                        )
                    )
                    continue
                if target_field in relationship_fields:
                    source_relationships[target_field].append((source_path, value))
                    continue
                if entity == "notification_outbox" and source_path == "claimToken":
                    continue
                source_aliases[target_field].append((source_path, value))

            implicit_references = {
                "event_registrations": {
                    "event_id": ("event_id", record.data.get("__event_id")),
                    "user_id": ("user_id", record.data.get("__user_uid")),
                },
                "lost_found_images": {
                    "report_id": ("__report_id", record.data.get("__report_id")),
                },
                "queue_counters": {
                    "queue_id": ("queue_id", record.document_id),
                },
                "notifications": {
                    "user_id": ("user_id", record.document_id),
                },
                "notification_preferences": {
                    "user_id": ("user_id", record.document_id),
                },
                "notification_outbox": {
                    "notification_id": ("notification_id", record.document_id),
                },
            }
            for target_field, candidate in implicit_references.get(entity, {}).items():
                if not source_relationships.get(target_field):
                    source_relationships[target_field].append(candidate)

            if entity in importer.AUDIT_LOG_ENTITIES and not source_aliases.get(
                "updated_at"
            ):
                fallback_update = record.source_update_time or _field_value(
                    record.data,
                    "createdAt" if "createdAt" in record.data else "created_at",
                )
                if fallback_update is not None:
                    source_aliases["updated_at"].append(("updated_at", fallback_update))

            for target_field, candidates in sorted(source_aliases.items()):
                if len(candidates) > 1:
                    field_mismatches.append(
                        _mismatch(
                            record,
                            candidates[0][0],
                            "AMBIGUOUS_SOURCE_FIELD_ALIAS",
                            [path for path, _ in candidates],
                            None,
                            target_field,
                        )
                    )
                    continue
                source_path, source_value = candidates[0]
                used_target_fields.add(target_field)
                target_value = getattr(target, target_field, None)

                if (
                    source_path in {"photoURL", "photoUrl", "photo_url"}
                    and target_field == "photo_url"
                ):
                    intentional_transformations.append(
                        {
                            "source_identity": _source_identity(record),
                            "field_path": source_path,
                            "rule_id": "PHOTO_URL_ALIAS",
                            "status": TRANSFORMATION_POLICY["PHOTO_URL_ALIAS"][
                                "status"
                            ],
                        }
                    )
                expected, actual, transforms = _normalized_pair(
                    entity, source_path, target_field, source_value, target_value
                )
                for transform in transforms:
                    rule = (
                        "SIGNED_URL_QUERY_FRAGMENT_REMOVED"
                        if transform == "IMAGE_URL_QUERY_AND_FRAGMENT_REMOVED"
                        else transform
                    )
                    if rule:
                        intentional_transformations.append(
                            {
                                "source_identity": _source_identity(record),
                                "field_path": source_path,
                                "rule_id": rule,
                                "status": TRANSFORMATION_POLICY[rule]["status"],
                            }
                        )
                if expected != actual:
                    target_type = getattr(target_value, "tzinfo", None)
                    category = (
                        "TIMESTAMP_MISMATCH"
                        if isinstance(target_value, datetime) or target_type is not None
                        else "NORMALIZATION_MISMATCH"
                        if transforms
                        else "VALUE_MISMATCH"
                    )
                    field_mismatches.append(
                        _mismatch(
                            record,
                            source_path,
                            category,
                            source_value,
                            target_value,
                            target_field,
                        )
                    )

            for target_field, candidates in sorted(source_relationships.items()):
                if (
                    len(candidates) > 1
                    and len(
                        {
                            json.dumps(_plain(value), sort_keys=True, default=str)
                            for _, value in candidates
                        }
                    )
                    > 1
                ):
                    field_mismatches.append(
                        _mismatch(
                            record,
                            candidates[0][0],
                            "AMBIGUOUS_SOURCE_FIELD_ALIAS",
                            [path for path, _ in candidates],
                            None,
                            target_field,
                        )
                    )
                    continue
                source_path, source_id = candidates[0]
                relation_entity = RELATION_TARGETS.get(entity, {}).get(target_field)
                target_id = getattr(target, target_field, None)
                if target_id is not None:
                    target_id = str(target_id)
                if relation_entity is None:
                    continue
                related_entry = source_ledger_entry(relation_entity, source_id)
                expected_target_id = (
                    related_entry.target_id
                    if related_entry is not None and related_entry.status == "MIGRATED"
                    else None
                )
                if (
                    source_id is not None
                    and source_id != ""
                    and expected_target_id is None
                ):
                    field_mismatches.append(
                        _reference_mismatch(
                            record,
                            source_path,
                            target_field,
                            "UNRESOLVED_REFERENCE",
                            source_id,
                            target_id,
                        )
                    )
                elif (
                    str(expected_target_id) if expected_target_id is not None else None
                ) != target_id:
                    field_mismatches.append(
                        _reference_mismatch(
                            record,
                            source_path,
                            target_field,
                            "UNRESOLVED_REFERENCE"
                            if target_id is None and source_id
                            else "RELATIONSHIP_MISMATCH",
                            source_id,
                            target_id,
                        )
                    )

            for validation_rule, candidates in sorted(source_validation_values.items()):
                normalized_candidates = {
                    json.dumps(_plain(value), sort_keys=True, default=str)
                    for _, value in candidates
                }
                if len(normalized_candidates) > 1:
                    field_mismatches.append(
                        _mismatch(
                            record,
                            candidates[0][0],
                            "AMBIGUOUS_SOURCE_FIELD_ALIAS",
                            [path for path, _ in candidates],
                            None,
                        )
                    )
                    continue
                source_path, source_id = candidates[0]
                if source_id is None or source_id == "":
                    continue

                if validation_rule in {"queue_campus", "event_campus"}:
                    parent_entity = (
                        "queues" if validation_rule == "queue_campus" else "events"
                    )
                    parent_model = importer.ENTITY_MODELS[parent_entity]
                    parent_id = (
                        target.queue_id
                        if parent_entity == "queues"
                        else target.event_id
                    )
                    parent = await session.get(parent_model, parent_id)
                    campus_entry = source_ledger_entry("campuses", source_id)
                    expected_campus_id = (
                        campus_entry.target_id
                        if campus_entry is not None
                        and campus_entry.status == "MIGRATED"
                        else None
                    )
                    actual_campus_id = (
                        str(parent.campus_id) if parent is not None else None
                    )
                    if expected_campus_id is None or parent is None:
                        field_mismatches.append(
                            _reference_mismatch(
                                record,
                                source_path,
                                f"{parent_entity}.campus_id",
                                "UNRESOLVED_REFERENCE",
                                source_id,
                                actual_campus_id,
                            )
                        )
                    elif str(expected_campus_id) != actual_campus_id:
                        field_mismatches.append(
                            _reference_mismatch(
                                record,
                                source_path,
                                f"{parent_entity}.campus_id",
                                "RELATIONSHIP_MISMATCH",
                                source_id,
                                actual_campus_id,
                            )
                        )
                elif validation_rule == "notification_user":
                    user_entry = source_ledger_entry("users", source_id)
                    notification_model = importer.ENTITY_MODELS["notifications"]
                    notification = await session.get(
                        notification_model, target.notification_id
                    )
                    expected_user_id = (
                        user_entry.target_id
                        if user_entry is not None and user_entry.status == "MIGRATED"
                        else None
                    )
                    actual_user_id = (
                        str(notification.user_id) if notification is not None else None
                    )
                    if expected_user_id is None or notification is None:
                        field_mismatches.append(
                            _reference_mismatch(
                                record,
                                source_path,
                                "notification.user_id",
                                "UNRESOLVED_REFERENCE",
                                source_id,
                                actual_user_id,
                            )
                        )
                    elif str(expected_user_id) != actual_user_id:
                        field_mismatches.append(
                            _reference_mismatch(
                                record,
                                source_path,
                                "notification.user_id",
                                "RELATIONSHIP_MISMATCH",
                                source_id,
                                actual_user_id,
                            )
                        )
                elif validation_rule == "delivery_user":
                    user_entry = source_ledger_entry("users", source_id)
                    device_model = importer.ENTITY_MODELS["user_devices"]
                    device = (
                        await session.get(device_model, target.device_id)
                        if target.device_id is not None
                        else None
                    )
                    expected_user_id = (
                        user_entry.target_id
                        if user_entry is not None and user_entry.status == "MIGRATED"
                        else None
                    )
                    actual_user_id = str(device.user_id) if device is not None else None
                    if expected_user_id is None or device is None:
                        field_mismatches.append(
                            _reference_mismatch(
                                record,
                                source_path,
                                "device.user_id",
                                "UNRESOLVED_REFERENCE",
                                source_id,
                                actual_user_id,
                            )
                        )
                    elif str(expected_user_id) != actual_user_id:
                        field_mismatches.append(
                            _reference_mismatch(
                                record,
                                source_path,
                                "device.user_id",
                                "RELATIONSHIP_MISMATCH",
                                source_id,
                                actual_user_id,
                            )
                        )

            if entity in importer.AUDIT_LOG_ENTITIES:
                try:
                    relation_entity, source_entity_id, _entity_type = (
                        importer.resolve_audit_entity_reference(entity, record.data)
                    )
                except importer.MigrationRecordError:
                    relation_entity = None
                    source_entity_id = None
                if relation_entity is not None and source_entity_id is not None:
                    related_entry = source_ledger_entry(
                        relation_entity, source_entity_id
                    )
                    mapped_id = (
                        related_entry.target_id
                        if related_entry is not None
                        and related_entry.status == "MIGRATED"
                        else None
                    )
                    target_entity_id = str(target.entity_id)
                    if mapped_id is None:
                        field_mismatches.append(
                            _reference_mismatch(
                                record,
                                "audit_entity_reference",
                                "entity_id",
                                "UNRESOLVED_REFERENCE",
                                source_entity_id,
                                target_entity_id,
                            )
                        )
                    elif str(mapped_id) != target_entity_id:
                        field_mismatches.append(
                            _reference_mismatch(
                                record,
                                "audit_entity_reference",
                                "entity_id",
                                "RELATIONSHIP_MISMATCH",
                                source_entity_id,
                                target_entity_id,
                            )
                        )

            if entity == "notification_deliveries":
                notification_candidates = source_validation_values.get(
                    "delivery_notification", []
                )
                source_notification_id = (
                    notification_candidates[0][1] if notification_candidates else None
                )
                notification_entry = source_ledger_entry(
                    "notifications", source_notification_id
                )
                expected_outbox_id = None
                if (
                    notification_entry is not None
                    and notification_entry.status == "MIGRATED"
                ):
                    notification_id = importer.parse_migration_uuid(
                        notification_entry.target_id
                    )
                    if notification_id is not None:
                        outbox_model = importer.ENTITY_MODELS["notification_outbox"]
                        outbox = await session.scalar(
                            select(outbox_model).where(
                                outbox_model.notification_id == notification_id
                            )
                        )
                        if outbox is not None:
                            expected_outbox_id = str(outbox.id)
                actual_outbox_id = (
                    str(target.outbox_id) if target.outbox_id is not None else None
                )
                if expected_outbox_id != actual_outbox_id:
                    field_mismatches.append(
                        _reference_mismatch(
                            record,
                            "notificationId",
                            "outbox_id",
                            "UNRESOLVED_REFERENCE"
                            if expected_outbox_id is None
                            else "RELATIONSHIP_MISMATCH",
                            source_notification_id,
                            actual_outbox_id,
                        )
                    )

            for target_field in sorted(
                relationship_fields - source_relationships.keys()
            ):
                target_id = getattr(target, target_field, None)
                if (
                    target_id is not None
                    and target_field in RELATION_TARGETS.get(entity, {})
                    and not (
                        entity in importer.AUDIT_LOG_ENTITIES
                        and target_field == "campus_id"
                    )
                ):
                    field_mismatches.append(
                        _reference_mismatch(
                            record,
                            target_field,
                            target_field,
                            "UNEXPECTED_TARGET_RELATIONSHIP",
                            None,
                            target_id,
                        )
                    )

            known_target_fields = (
                used_target_fields | relationship_fields | exempt_target_fields
            )
            for target_field in sorted(attr_names - known_target_fields):
                value = getattr(target, target_field, None)
                if value is not None:
                    if (
                        entity == "user_devices"
                        and target_field == "provider"
                        and value == "FCM"
                        and any(
                            source_path == "token" for source_path, _ in source_fields
                        )
                        and not any(
                            source_path == "provider"
                            for source_path, _ in source_fields
                        )
                    ):
                        intentional_transformations.append(
                            {
                                "source_identity": _source_identity(record),
                                "field_path": "provider",
                                "rule_id": "LEGACY_FCM_PROVIDER_DEFAULTED",
                                "status": TRANSFORMATION_POLICY[
                                    "LEGACY_FCM_PROVIDER_DEFAULTED"
                                ]["status"],
                            }
                        )
                        continue
                    field_mismatches.append(
                        _mismatch(
                            record,
                            target_field,
                            "UNEXPECTED_TARGET_FIELD",
                            None,
                            value,
                            target_field,
                        )
                    )

    known_target_tables = {
        model.__tablename__ for model in importer.ENTITY_MODELS.values()
    }
    for entry in ledgers:
        if (
            entry.status != "MIGRATED"
            or entry.target_table not in known_target_tables
            or (entry.source_collection, entry.source_document_id) in identity_keys
        ):
            continue
        missing_source_records.append(
            {
                "collection": entry.source_collection,
                "document_id_hash": importer.redact_migration_identifier(
                    entry.source_document_id
                ),
                "target_table": entry.target_table,
                "category": "MISSING_SOURCE_RECORD",
            }
        )

    supported_derived_collections = {"campus_codes", "queue_active_entries"}
    for collection, items in db.documents.items():
        if (
            collection in mapped_collection_names
            or collection in supported_derived_collections
            or re.fullmatch(r"events/[^/]+/registrations", collection)
        ):
            continue
        if collection == "lostFoundImages":
            continue
        for document in items:
            field_mismatches.append(
                {
                    "source_identity": {
                        "collection": _redacted_collection_path(collection),
                        "document_id_hash": importer.redact_migration_identifier(
                            document.id
                        ),
                    },
                    "field_path": "$",
                    "target_path": None,
                    "category": "UNSUPPORTED_COLLECTION",
                    "source_value": "[redacted]",
                    "target_value": None,
                }
            )

    existing_transforms = {
        transformation
        for entry in ledgers
        for transformation in (entry.transformations or [])
    }
    emitted_transformations = {
        (
            item["source_identity"]["collection"],
            item["source_identity"]["document_id_hash"],
            item["rule_id"],
        )
        for item in intentional_transformations
    }
    for entry in ledgers:
        identity = {
            "collection": entry.source_collection,
            "document_id_hash": importer.redact_migration_identifier(
                entry.source_document_id
            ),
        }
        for transformation in entry.transformations or []:
            key = (
                identity["collection"],
                identity["document_id_hash"],
                transformation,
            )
            if key in emitted_transformations:
                continue
            emitted_transformations.add(key)
            intentional_transformations.append(
                {
                    "source_identity": identity,
                    "rule_id": transformation,
                    "status": TRANSFORMATION_POLICY.get(
                        transformation, {"status": "manual_review"}
                    )["status"],
                }
            )
    discrepancies = [
        _discrepancy_record(item)
        for item in (
            field_mismatches
            + missing_target_records
            + missing_source_records
            + missing_required_fields
            + unsupported_fields
        )
    ]
    _append_summary_discrepancies(report, discrepancies)
    unique_discrepancies = {
        (
            item.get("collection"),
            item.get("source_identity", {}).get("document_id_hash"),
            item.get("target_identity", {}).get("document_id_hash"),
            item["field_path"],
            item["category"],
        ): item
        for item in discrepancies
    }
    report.update(
        {
            "source_format": EXPORT_FORMAT,
            "export_version": EXPORT_VERSION,
            "export_complete": True,
            "export_document_count": export.document_count,
            "source_sha256": export.source_sha256,
            "source_file_size_bytes": export.source_file_size_bytes,
            "target_alembic_revision": target_alembic_revision,
            "discrepancies": sorted(
                unique_discrepancies.values(),
                key=lambda item: (
                    item.get("collection") or "",
                    item.get("source_identity", {}).get("document_id_hash", ""),
                    item["field_path"],
                    item["category"],
                ),
            ),
            "collections_discovered": len(inventory),
            "collection_inventory": inventory,
            "mapped_collections": sorted(
                item["collection"]
                for item in inventory
                if item["classification"] == "MIGRATED"
            ),
            "unsupported_collections": unsupported_collections,
            "missing_target_records": sorted(
                missing_target_records,
                key=lambda item: (
                    item["collection"],
                    item["document_id_hash"],
                    item["reason"],
                ),
            ),
            "missing_source_records": sorted(
                missing_source_records,
                key=lambda item: (item["collection"], item["document_id_hash"]),
            ),
            "duplicate_source_identities": [],
            "missing_required_fields": sorted(
                missing_required_fields,
                key=lambda item: (
                    item["source_identity"]["collection"],
                    item["source_identity"]["document_id_hash"],
                    item["field_path"],
                ),
            ),
            "unsupported_fields": sorted(
                unsupported_fields,
                key=lambda item: (
                    item["source_identity"]["collection"],
                    item["source_identity"]["document_id_hash"],
                    item["field_path"],
                ),
            ),
            "field_mismatches": sorted(
                field_mismatches,
                key=lambda item: (
                    item["source_identity"]["collection"],
                    item["source_identity"]["document_id_hash"],
                    item["field_path"],
                    item["category"],
                ),
            ),
            "unresolved_references": sorted(
                (
                    mismatch
                    for mismatch in field_mismatches
                    if mismatch["category"] == "UNRESOLVED_REFERENCE"
                ),
                key=lambda item: (
                    item["source_identity"]["collection"],
                    item["source_identity"]["document_id_hash"],
                    item["field_path"],
                ),
            ),
            "relationship_mismatches": sorted(
                (
                    mismatch
                    for mismatch in field_mismatches
                    if mismatch["category"]
                    in {
                        "UNRESOLVED_REFERENCE",
                        "RELATIONSHIP_MISMATCH",
                        "UNEXPECTED_TARGET_RELATIONSHIP",
                    }
                ),
                key=lambda item: (
                    item["source_identity"]["collection"],
                    item["source_identity"]["document_id_hash"],
                    item["field_path"],
                ),
            ),
            "timestamp_mismatches": sorted(
                (
                    mismatch
                    for mismatch in field_mismatches
                    if mismatch["category"] == "TIMESTAMP_MISMATCH"
                ),
                key=lambda item: (
                    item["source_identity"]["collection"],
                    item["source_identity"]["document_id_hash"],
                    item["field_path"],
                ),
            ),
            "normalization_differences": sorted(
                (
                    mismatch
                    for mismatch in field_mismatches
                    if mismatch["category"] == "NORMALIZATION_MISMATCH"
                ),
                key=lambda item: (
                    item["source_identity"]["collection"],
                    item["source_identity"]["document_id_hash"],
                    item["field_path"],
                ),
            ),
            "intentional_transformations": sorted(
                intentional_transformations,
                key=lambda item: (
                    item["source_identity"]["collection"],
                    item["source_identity"]["document_id_hash"],
                    item.get("field_path", ""),
                    item["rule_id"],
                ),
            ),
            "transformation_policy": TRANSFORMATION_POLICY,
            "unclassified_ledger_transformations": sorted(
                existing_transforms - _KNOWN_LEDGER_TRANSFORMATIONS
            ),
        }
    )
    return report
