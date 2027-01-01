"""Import Firestore export data into the PostgreSQL application models."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.device_tokens import (
    DeviceTokenEncryptionError,
    decrypt_device_token,
    encrypt_device_token,
)
from app.models.audit import AuditLog, NotificationDelivery
from app.models.campus import Campus
from app.models.content import (
    Announcement,
    AnnouncementCategory,
    AnnouncementPriority,
    AnnouncementStatus,
    Event,
    EventCategory,
    EventRegistration,
    EventStatus,
)
from app.models.identity import User, UserRole, UserStatus
from app.models.lost_found import (
    ClaimStatus,
    LostFoundClaim,
    LostFoundImage,
    LostFoundMatch,
    LostFoundReport,
    ReportCategory,
    ReportStatus,
    ReportType,
)
from app.models.migration import FirestoreMigrationDocument
from app.models.notifications import (
    DevicePlatform,
    Notification,
    NotificationOutbox,
    NotificationPreferences,
    NotificationType,
    UserDevice,
)
from app.models.queues import Queue, QueueCounter, QueueEntry, QueueEntryStatus


AUDIT_LOG_ENTITIES = {
    "audit_logs",
    "campus_assignment_audit",
    "queue_audit_logs",
    "lost_found_audit_logs",
    "event_audit_logs",
    "announcement_audit_logs",
}

COLLECTION_ALIASES = {
    "campuses": ("campuses",),
    "users": ("users",),
    "queues": ("queues",),
    "queue_counters": ("queue_counters", "queueCounters"),
    "queue_entries": ("queue_entries", "queueEntries"),
    "lost_found_reports": ("lost_found_reports", "lostFoundReports"),
    "lost_found_claims": ("lost_found_claims", "lostFoundClaims"),
    "lost_found_matches": ("lost_found_matches", "lostFoundMatches"),
    "announcements": ("announcements",),
    "events": ("events",),
    "notifications": ("notifications",),
    "notification_preferences": ("notification_preferences", "notificationPreferences"),
    "user_devices": ("user_devices", "notificationDevices"),
    "notification_outbox": ("notification_outbox", "notificationOutbox"),
    "notification_deliveries": ("notification_deliveries", "notificationDeliveries"),
    "audit_logs": ("audit_logs",),
    "campus_assignment_audit": ("campus_assignment_audit",),
    "queue_audit_logs": ("queue_audit_logs",),
    "lost_found_audit_logs": ("lost_found_audit_logs",),
    "event_audit_logs": ("event_audit_logs",),
    "announcement_audit_logs": ("announcement_audit_logs",),
}
ENTITY_LEDGER_COLLECTIONS = {
    **COLLECTION_ALIASES,
    "event_registrations": ("eventRegistrations",),
    "lost_found_images": ("lostFoundImages",),
}
MIGRATION_COLLECTIONS = tuple(
    dict.fromkeys(name for aliases in COLLECTION_ALIASES.values() for name in aliases)
) + (
    "eventRegistrations",
    "lostFoundImages",
    "campus_codes",
    "queue_active_entries",
)

COLLECTION_CLASSIFICATIONS = {
    name: "MIGRATED" for aliases in COLLECTION_ALIASES.values() for name in aliases
}
COLLECTION_CLASSIFICATIONS.update(
    {
        "eventRegistrations": "MIGRATED",
        "lostFoundImages": "DERIVED",
        "campus_codes": "DERIVED",
        "queue_active_entries": "DERIVED",
    }
)

ENTITY_MODELS = {
    "campuses": Campus,
    "users": User,
    "queues": Queue,
    "queue_counters": QueueCounter,
    "queue_entries": QueueEntry,
    "lost_found_reports": LostFoundReport,
    "lost_found_claims": LostFoundClaim,
    "lost_found_matches": LostFoundMatch,
    "lost_found_images": LostFoundImage,
    "announcements": Announcement,
    "events": Event,
    "event_registrations": EventRegistration,
    "notifications": Notification,
    "notification_preferences": NotificationPreferences,
    "user_devices": UserDevice,
    "notification_outbox": NotificationOutbox,
    "notification_deliveries": NotificationDelivery,
    "audit_logs": AuditLog,
    "campus_assignment_audit": AuditLog,
    "queue_audit_logs": AuditLog,
    "lost_found_audit_logs": AuditLog,
    "event_audit_logs": AuditLog,
    "announcement_audit_logs": AuditLog,
}


class MigrationRecordError(ValueError):
    """Report a migration validation failure identified by a stable code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SourceRecord:
    """Represent one normalized source document and its migration metadata."""

    entity: str
    source_collection: str
    document_id: str
    data: dict[str, Any]
    error_code: str | None = None
    source_update_time: datetime | None = None


@dataclass
class MigrationCounts:
    """Track migrated, skipped, and failed records by entity type."""

    campuses: int = 0
    users: int = 0
    queues: int = 0
    queue_counters: int = 0
    queue_entries: int = 0
    lost_found: int = 0
    lost_found_claims: int = 0
    lost_found_matches: int = 0
    lost_found_images: int = 0
    announcements: int = 0
    events: int = 0
    event_registrations: int = 0
    notifications: int = 0
    notification_preferences: int = 0
    user_devices: int = 0
    notification_outbox: int = 0
    notification_deliveries: int = 0
    audit_logs: int = 0
    skipped: int = 0
    errors: int = 0

    def as_dict(self) -> dict[str, int]:
        """Perform the as dict operation."""
        return {name: value for name, value in vars(self).items()}


def _json_value(value: Any) -> Any:
    """Perform the json value operation."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (datetime, date, UUID)):
        return value.isoformat() if isinstance(value, (datetime, date)) else str(value)
    return value


def _json_document(value: Any) -> Any:
    """Perform the json document operation."""
    return json.loads(json.dumps(_json_value(value), default=str))


def _checksum(data: Any) -> str:
    """Perform the checksum operation."""
    encoded = json.dumps(
        _json_value(data),
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _source_checksum(record: SourceRecord) -> str:
    """Perform the source checksum operation."""
    if (
        record.entity
        in {
            "audit_logs",
            "campus_assignment_audit",
            "queue_audit_logs",
            "lost_found_audit_logs",
            "event_audit_logs",
            "announcement_audit_logs",
        }
        and record.source_update_time is not None
    ):
        return _checksum(
            {
                "data": record.data,
                "source_update_time": record.source_update_time,
            }
        )
    return _checksum(record.data)


def _target_checksum(target: Any) -> str:
    """Perform the target checksum operation."""
    values = {
        attribute.key: getattr(target, attribute.key)
        for attribute in target.__mapper__.column_attrs
    }
    return _checksum(values)


def _target_identifier(target: Any) -> str:
    """Perform the target identifier operation."""
    primary_key = target.__mapper__.primary_key[0].key
    return str(getattr(target, primary_key))


def _source_value(data: dict[str, Any], *names: str, default: Any = None) -> Any:
    """Perform the source value operation."""
    for name in names:
        if name in data:
            return data[name]
    return default


def _required_value(data: dict[str, Any], field_name: str, *names: str) -> Any:
    """Perform the required value operation."""
    value = _source_value(data, *names)
    if value is None or value == "":
        raise MigrationRecordError(f"MISSING_{field_name.upper()}")
    return value


def _parse_datetime(value: Any, field_name: str) -> datetime:
    """Parse datetime."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise MigrationRecordError(f"INVALID_{field_name.upper()}") from exc
    else:
        raise MigrationRecordError(f"MISSING_OR_INVALID_{field_name.upper()}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_migration_datetime(value: Any, field_name: str) -> datetime:
    """Parse a source timestamp for migration reconciliation."""
    return _parse_datetime(value, field_name)


def _optional_datetime(
    data: dict[str, Any],
    field_name: str,
    *names: str,
    fallback: datetime | None = None,
) -> datetime | None:
    """Perform the optional datetime operation."""
    value = _source_value(data, *names)
    if value is None:
        return fallback
    return _parse_datetime(value, field_name)


def _timestamps(
    data: dict[str, Any],
    *,
    existing: Any = None,
    created_fallback: datetime | None = None,
    updated_fallback: datetime | None = None,
) -> tuple[datetime, datetime, list[str]]:
    """Perform the timestamps operation."""
    transformations: list[str] = []
    created_value = _source_value(data, "createdAt", "created_at")
    if created_value is not None:
        created_at = _parse_datetime(created_value, "created_at")
    elif existing is not None:
        created_at = existing.created_at
        transformations.append("CREATED_AT_RETAINED_FROM_EXISTING_TARGET")
    elif created_fallback is not None:
        created_at = created_fallback
        transformations.append("CREATED_AT_DERIVED_FROM_SOURCE")
    else:
        raise MigrationRecordError("MISSING_CREATED_AT")

    updated_value = _source_value(data, "updatedAt", "updated_at")
    if updated_value is not None:
        updated_at = _parse_datetime(updated_value, "updated_at")
    elif existing is not None:
        updated_at = existing.updated_at
        transformations.append("UPDATED_AT_RETAINED_FROM_EXISTING_TARGET")
    elif updated_fallback is not None:
        updated_at = updated_fallback
        transformations.append("UPDATED_AT_DERIVED_FROM_SOURCE")
    else:
        updated_at = created_at
        transformations.append("UPDATED_AT_DERIVED_FROM_CREATED_AT")
    return created_at, updated_at, transformations


def _source_datetime_or_none(data: dict[str, Any], *names: str) -> datetime | None:
    """Perform the source datetime or none operation."""
    value = _source_value(data, *names)
    return None if value is None else _parse_datetime(value, names[0])


def _integer(value: Any, field_name: str, *, minimum: int | None = None) -> int:
    """Perform the integer operation."""
    if isinstance(value, bool):
        raise MigrationRecordError(f"INVALID_{field_name.upper()}")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
        parsed = int(value)
    else:
        raise MigrationRecordError(f"INVALID_{field_name.upper()}")
    if minimum is not None and parsed < minimum:
        raise MigrationRecordError(f"INVALID_{field_name.upper()}")
    return parsed


def _boolean(value: Any, field_name: str) -> bool:
    """Perform the boolean operation."""
    if not isinstance(value, bool):
        raise MigrationRecordError(f"INVALID_{field_name.upper()}")
    return value


def _enum(enum_type: type[Enum], value: Any, field_name: str) -> Any:
    """Perform the enum operation."""
    if isinstance(value, enum_type):
        return value
    try:
        return enum_type(str(value).upper())
    except (TypeError, ValueError) as exc:
        raise MigrationRecordError(f"INVALID_{field_name.upper()}") from exc


def _role_list(value: Any, field_name: str) -> list[str]:
    """Perform the role list operation."""
    if not isinstance(value, list) or not value:
        raise MigrationRecordError(f"INVALID_{field_name.upper()}")
    allowed = {"STUDENT", "FACULTY", "STAFF"}
    roles = [str(role).upper() for role in value]
    if any(role not in allowed for role in roles) or len(set(roles)) != len(roles):
        raise MigrationRecordError(f"INVALID_{field_name.upper()}")
    return roles


def _email(value: Any) -> str:
    """Perform the email operation."""
    if not isinstance(value, str) or not value.strip() or "@" not in value:
        raise MigrationRecordError("INVALID_EMAIL")
    return value.strip().lower()


def _email_if_valid(value: Any) -> str | None:
    """Perform the email if valid operation."""
    if not isinstance(value, str) or not value.strip() or "@" not in value:
        return None
    return value.strip().lower()


def _uuid(value: str | None) -> UUID | None:
    """Perform the uuid operation."""
    if not value:
        return None
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def parse_migration_uuid(value: str | None) -> UUID | None:
    """Parse a persisted target identifier, returning None when it is invalid."""
    return _uuid(value)


def _failure_code(exc: Exception) -> str:
    """Perform the failure code operation."""
    if isinstance(exc, MigrationRecordError):
        return exc.code
    if isinstance(exc, IntegrityError):
        original = getattr(exc, "orig", None)
        constraint = getattr(getattr(original, "diag", None), "constraint_name", None)
        return (
            f"TARGET_CONSTRAINT_FAILURE:{constraint}"
            if constraint
            else "TARGET_CONSTRAINT_FAILURE"
        )
    if isinstance(exc, DataError):
        return "TARGET_DATA_FAILURE"
    if isinstance(exc, DBAPIError):
        sqlstate = _database_sqlstate(exc)
        if sqlstate and sqlstate.startswith("22"):
            return "TARGET_DATA_FAILURE"
        if sqlstate and sqlstate.startswith("23"):
            return "TARGET_CONSTRAINT_FAILURE"
        return "TARGET_DATABASE_FAILURE"
    return "MIGRATION_RECORD_FAILURE"


def _database_sqlstate(exc: DBAPIError) -> str | None:
    """Perform the database sqlstate operation."""
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    return sqlstate if isinstance(sqlstate, str) else None


def _simple_records(db: Any, entity: str) -> list[SourceRecord]:
    """Perform the simple records operation."""
    records: list[SourceRecord] = []
    aliases = ENTITY_LEDGER_COLLECTIONS.get(entity, (entity,))
    by_id: dict[str, list[tuple[str, dict[str, Any], datetime | None]]] = defaultdict(
        list
    )
    for collection_name in aliases:
        for document in sorted(
            db.collection(collection_name).stream(),
            key=lambda item: str(item.id),
        ):
            by_id[str(document.id)].append(
                (
                    collection_name,
                    document.to_dict() or {},
                    getattr(document, "update_time", None),
                )
            )
    for document_id, candidates in sorted(by_id.items()):
        duplicate_error = (
            "DUPLICATE_DOCUMENT_ID_ACROSS_COLLECTION_ALIASES"
            if len(candidates) > 1
            else None
        )
        for collection_name, data, update_time in candidates:
            records.append(
                SourceRecord(
                    entity=entity,
                    source_collection=collection_name,
                    document_id=document_id,
                    data=data,
                    error_code=duplicate_error,
                    source_update_time=update_time,
                )
            )
    return records


def _event_registration_records(db: Any) -> list[SourceRecord]:
    """Perform the event registration records operation."""
    records: list[SourceRecord] = []
    events = sorted(db.collection("events").stream(), key=lambda item: str(item.id))
    for event in events:
        event_ref = getattr(event, "reference", None)
        if event_ref is None:
            event_ref = db.collection("events").document(event.id)
        registrations = sorted(
            event_ref.collection("registrations").stream(),
            key=lambda item: str(item.id),
        )
        for registration in registrations:
            records.append(
                SourceRecord(
                    entity="event_registrations",
                    source_collection="eventRegistrations",
                    document_id=f"{event.id}/{registration.id}",
                    data={
                        **(registration.to_dict() or {}),
                        "__event_id": str(event.id),
                        "__user_uid": str(registration.id),
                    },
                )
            )
    return records


def _image_records(db: Any) -> list[SourceRecord]:
    """Perform the image records operation."""
    records: list[SourceRecord] = []
    for report in _simple_records(db, "lost_found_reports"):
        images = report.data.get("images", [])
        if not isinstance(images, list):
            records.append(
                SourceRecord(
                    entity="lost_found_images",
                    source_collection="lostFoundImages",
                    document_id=f"{report.document_id}/#invalid",
                    data={},
                    error_code="INVALID_EMBEDDED_IMAGE_LIST",
                )
            )
            continue
        for index, image in enumerate(images):
            if not isinstance(image, dict):
                image_id = f"#{index}"
                data = {}
                error_code = "INVALID_EMBEDDED_IMAGE_METADATA"
            else:
                image_id = str(image.get("image_id") or f"#{index}")
                data = {**image, "__report_id": report.document_id}
                error_code = None
            records.append(
                SourceRecord(
                    entity="lost_found_images",
                    source_collection="lostFoundImages",
                    document_id=f"{report.document_id}/{image_id}",
                    data=data,
                    error_code=error_code
                    or ("DUPLICATE_PARENT_REPORT_ALIAS" if report.error_code else None),
                )
            )
    return records


def source_records(db: Any) -> dict[str, list[SourceRecord]]:
    """Perform the source records operation."""
    records = {entity: _simple_records(db, entity) for entity in COLLECTION_ALIASES}
    records["event_registrations"] = _event_registration_records(db)
    records["lost_found_images"] = _image_records(db)
    return records


async def inventory_firestore(db: Any) -> dict[str, int]:
    """Perform the inventory firestore operation."""
    inventory: dict[str, int] = {}
    for collection_name in MIGRATION_COLLECTIONS:
        if collection_name == "eventRegistrations":
            inventory[collection_name] = len(_event_registration_records(db))
        elif collection_name == "lostFoundImages":
            inventory[collection_name] = len(_image_records(db))
        else:
            inventory[collection_name] = sum(
                1 for _ in db.collection(collection_name).stream()
            )
    return inventory


async def _migration_entry(
    session: AsyncSession,
    source_collection: str,
    document_id: str,
) -> FirestoreMigrationDocument | None:
    """Perform the migration entry operation."""
    return await session.scalar(
        select(FirestoreMigrationDocument).where(
            FirestoreMigrationDocument.source_collection == source_collection,
            FirestoreMigrationDocument.source_document_id == document_id,
        )
    )


async def _target_for_entry(
    session: AsyncSession,
    entry: FirestoreMigrationDocument | None,
    model: type,
) -> Any | None:
    """Perform the target for entry operation."""
    if entry is None or not entry.target_id:
        return None
    target_id = _uuid(entry.target_id)
    if target_id is None:
        return None
    return await session.get(model, target_id)


async def get_migration_target(
    session: AsyncSession,
    entry: FirestoreMigrationDocument | None,
    model: type,
) -> Any | None:
    """Resolve the PostgreSQL target referenced by a migration ledger entry."""
    return await _target_for_entry(session, entry, model)


async def _record_migration(
    session: AsyncSession,
    record: SourceRecord,
    target_table: str,
    target: Any | None,
    *,
    status: str = "MIGRATED",
    error_code: str | None = None,
    transformations: list[str] | None = None,
    previous: FirestoreMigrationDocument | None = None,
) -> None:
    """Perform the record migration operation."""
    entry = previous or await _migration_entry(
        session,
        record.source_collection,
        record.document_id,
    )
    values = {
        "target_table": target_table,
        "target_id": _target_identifier(target)
        if target is not None
        else (entry.target_id if entry else ""),
        "checksum": _source_checksum(record),
        "target_checksum": _target_checksum(target)
        if target is not None
        else (entry.target_checksum if entry else None),
        "status": status,
        "error_message": error_code,
        "transformations": sorted(set(transformations or [])) or None,
    }
    if entry is None:
        session.add(
            FirestoreMigrationDocument(
                source_collection=record.source_collection,
                source_document_id=record.document_id,
                **values,
            )
        )
    else:
        for name, value in values.items():
            setattr(entry, name, value)
    await session.flush()


async def _persist_record(
    session: AsyncSession,
    record: SourceRecord,
    target_table: str,
    model: type,
    mapper: Callable[
        [SourceRecord, FirestoreMigrationDocument | None],
        Awaitable[tuple[Any, list[str]]],
    ],
    counts: MigrationCounts,
    count_field: str,
) -> Any | None:
    """Perform the persist record operation."""
    previous = await _migration_entry(
        session,
        record.source_collection,
        record.document_id,
    )
    if (
        previous is not None
        and previous.status == "MIGRATED"
        and previous.checksum == _source_checksum(record)
    ):
        existing_target = await _target_for_entry(session, previous, model)
        if existing_target is not None:
            counts.skipped += 1
            return existing_target

    savepoint = await session.begin_nested()
    try:
        if record.error_code:
            raise MigrationRecordError(record.error_code)
        target, transformations = await mapper(record, previous)
        await session.flush()
        await _record_migration(
            session,
            record,
            target_table,
            target,
            transformations=transformations,
            previous=previous,
        )
        await savepoint.commit()
        await session.commit()
        setattr(counts, count_field, getattr(counts, count_field) + 1)
        return target
    except (MigrationRecordError, DBAPIError) as exc:
        if isinstance(exc, DBAPIError):
            sqlstate = _database_sqlstate(exc)
            if not isinstance(exc, (IntegrityError, DataError)) and not (
                sqlstate and sqlstate.startswith(("22", "23"))
            ):
                await savepoint.rollback()
                raise
        await savepoint.rollback()
        await _record_migration(
            session,
            record,
            target_table,
            None,
            status="FAILED",
            error_code=_failure_code(exc),
        )
        await session.commit()
        counts.errors += 1
        return None


async def _mapped_targets(
    session: AsyncSession,
    entity: str,
    model: type,
) -> dict[str, Any]:
    """Perform the mapped targets operation."""
    result: dict[str, Any] = {}
    aliases = COLLECTION_ALIASES.get(entity, (entity,))
    entries = await session.scalars(
        select(FirestoreMigrationDocument).where(
            FirestoreMigrationDocument.source_collection.in_(aliases),
            FirestoreMigrationDocument.status == "MIGRATED",
        )
    )
    for entry in entries:
        target = await _target_for_entry(session, entry, model)
        if target is not None:
            result[entry.source_document_id] = target
    return result


async def reconcile_users(session: AsyncSession, db: Any) -> MigrationCounts:
    """Perform the reconcile users operation."""
    counts = MigrationCounts()
    campus_records = _simple_records(db, "campuses")
    user_records = _simple_records(db, "users")
    campus_source_ids: dict[str, Campus] = {}

    campus_codes = Counter(
        str(_source_value(record.data, "code", default="")).strip()
        for record in campus_records
        if _source_value(record.data, "code", default="")
    )

    async def map_campus(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[Campus, list[str]]:
        """Perform the map campus operation."""
        data = record.data
        code = str(_required_value(data, "campus_code", "code")).strip()
        name = str(_required_value(data, "campus_name", "name")).strip()
        if campus_codes[code] > 1:
            raise MigrationRecordError("DUPLICATE_CAMPUS_CODE")
        address = _source_value(data, "address", default={})
        if not isinstance(address, dict):
            raise MigrationRecordError("INVALID_CAMPUS_ADDRESS")
        target = await _target_for_entry(session, previous, Campus)
        if target is None:
            target = await session.scalar(select(Campus).where(Campus.code == code))
        if target is None:
            target = Campus(code=code, name=name)
            session.add(target)
        created_at, updated_at, transformations = _timestamps(
            data,
            existing=target if target.id else None,
        )
        target.name = name
        target.code = code
        target.description = _source_value(data, "description")
        target.address_line1 = str(
            _required_value(address, "address_line1", "addressLine1", "address_line1")
        ).strip()
        target.address_line2 = _source_value(address, "addressLine2", "address_line2")
        target.city = str(_required_value(address, "city", "city")).strip()
        target.state = str(_required_value(address, "state", "state")).strip()
        target.postal_code = str(
            _required_value(address, "postal_code", "postalCode", "postal_code")
        ).strip()
        target.country = str(_required_value(address, "country", "country")).strip()
        target.contact_email = _source_value(data, "contactEmail", "contact_email")
        target.contact_phone = _source_value(data, "contactPhone", "contact_phone")
        target.is_active = _boolean(
            _source_value(data, "isActive", "is_active", default=True),
            "is_active",
        )
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for record in campus_records:
        target = await _persist_record(
            session,
            record,
            "campuses",
            Campus,
            map_campus,
            counts,
            "campuses",
        )
        if target is not None:
            campus_source_ids[record.document_id] = target

    email_counts = Counter(
        email
        for record in user_records
        if (email := _email_if_valid(_source_value(record.data, "email"))) is not None
    )

    async def map_user(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[User, list[str]]:
        """Perform the map user operation."""
        data = record.data
        email = _email(_required_value(data, "email", "email"))
        if email_counts[email] > 1:
            raise MigrationRecordError("DUPLICATE_SOURCE_EMAIL")
        target = await _target_for_entry(session, previous, User)
        if target is None:
            target = await session.scalar(
                select(User).where(User.legacy_firebase_uid == record.document_id)
            )
        if target is None:
            target = await session.scalar(select(User).where(User.email == email))
        if target is None:
            target = User(email=email)
            session.add(target)
        if target.legacy_firebase_uid not in (None, record.document_id):
            raise MigrationRecordError("IDENTITY_EMAIL_UID_CONFLICT")
        role = _enum(UserRole, _required_value(data, "role", "role"), "role")
        status = _enum(UserStatus, _required_value(data, "status", "status"), "status")
        created_at, updated_at, transformations = _timestamps(
            data,
            existing=target if target.id else None,
        )
        target.legacy_firebase_uid = record.document_id
        target.email = email
        target.display_name = _source_value(data, "displayName", "display_name")
        target.photo_url = _source_value(data, "photoURL", "photoUrl", "photo_url")
        target.department = _source_value(data, "department")
        year = _source_value(data, "year")
        target.year = None if year is None else _integer(year, "year", minimum=1)
        target.role = role
        target.status = status
        target.email_verified = _boolean(
            _source_value(data, "emailVerified", "email_verified", default=False),
            "email_verified",
        )
        campus_key = "campusId" if "campusId" in data else "campus_id"
        if campus_key in data:
            source_campus_id = data[campus_key]
            if source_campus_id is None:
                target.campus_id = None
            else:
                campus = campus_source_ids.get(str(source_campus_id))
                if campus is None:
                    raise MigrationRecordError("USER_CAMPUS_MAPPING_MISSING")
                target.campus_id = campus.id
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for record in user_records:
        await _persist_record(
            session,
            record,
            "users",
            User,
            map_user,
            counts,
            "users",
        )
    return counts


async def _parent_targets(
    session: AsyncSession,
    entity: str,
    model: type,
) -> dict[str, Any]:
    """Perform the parent targets operation."""
    return await _mapped_targets(session, entity, model)


def _mapped_source_reference(
    mapping: dict[str, Any],
    source_id: Any,
    field_name: str,
) -> Any:
    """Perform the mapped source reference operation."""
    if not source_id:
        raise MigrationRecordError(f"MISSING_{field_name.upper()}")
    target = mapping.get(str(source_id))
    if target is None:
        raise MigrationRecordError(f"{field_name.upper()}_MAPPING_MISSING")
    return target


async def _migrate_queues(
    session: AsyncSession,
    db: Any,
    counts: MigrationCounts,
) -> tuple[dict[str, Queue], dict[str, Campus], dict[str, User]]:
    """Perform the migrate queues operation."""
    campuses = await _parent_targets(session, "campuses", Campus)
    users = await _parent_targets(session, "users", User)

    async def map_queue(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[Queue, list[str]]:
        """Perform the map queue operation."""
        data = record.data
        campus = _mapped_source_reference(
            campuses,
            _source_value(data, "campusId", "campus_id"),
            "queue_campus",
        )
        name = str(_required_value(data, "queue_name", "name")).strip()
        target = await _target_for_entry(session, previous, Queue)
        if target is None:
            target = Queue(campus_id=campus.id, name=name)
            session.add(target)
        created_at, updated_at, transformations = _timestamps(
            data, existing=target if target.id else None
        )
        estimated = _integer(
            _source_value(
                data, "estimatedServiceMinutes", "estimated_service_minutes", default=5
            ),
            "estimated_service_minutes",
            minimum=1,
        )
        capacity_value = _source_value(data, "maxCapacity", "max_capacity")
        capacity = (
            None
            if capacity_value is None
            else _integer(capacity_value, "max_capacity", minimum=1)
        )
        target.campus_id = campus.id
        target.name = name
        target.description = _source_value(data, "description")
        target.estimated_service_minutes = estimated
        target.max_capacity = capacity
        target.is_active = _boolean(
            _source_value(data, "isActive", "is_active", default=True), "is_active"
        )
        target.is_paused = _boolean(
            _source_value(data, "isPaused", "is_paused", default=False), "is_paused"
        )
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for record in _simple_records(db, "queues"):
        await _persist_record(
            session,
            record,
            "queues",
            Queue,
            map_queue,
            counts,
            "queues",
        )
    queues = await _parent_targets(session, "queues", Queue)
    return queues, campuses, users


async def _migrate_queue_entries(
    session: AsyncSession,
    db: Any,
    queues: dict[str, Queue],
    campuses: dict[str, Campus],
    users: dict[str, User],
    counts: MigrationCounts,
) -> None:
    """Perform the migrate queue entries operation."""
    seen_tokens: set[tuple[UUID, int]] = set()
    seen_active_users: set[tuple[UUID, UUID]] = set()

    async def map_entry(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[QueueEntry, list[str]]:
        """Perform the map entry operation."""
        data = record.data
        queue = _mapped_source_reference(
            queues,
            _source_value(data, "queueId", "queue_id"),
            "queue",
        )
        user = _mapped_source_reference(
            users,
            _source_value(data, "studentUid", "userUid", "userId", "user_id"),
            "queue_entry_user",
        )
        source_campus_id = _source_value(data, "campusId", "campus_id")
        if source_campus_id is not None:
            campus = campuses.get(str(source_campus_id))
            if campus is None or campus.id != queue.campus_id:
                raise MigrationRecordError("QUEUE_ENTRY_CAMPUS_MISMATCH")
        token = _integer(
            _required_value(data, "token_number", "tokenNumber", "token_number"),
            "token_number",
            minimum=1,
        )
        status = _enum(
            QueueEntryStatus,
            _source_value(data, "status", default="WAITING"),
            "queue_entry_status",
        )
        token_key = (queue.id, token)
        active_key = (queue.id, user.id)
        if token_key in seen_tokens:
            raise MigrationRecordError("DUPLICATE_QUEUE_TOKEN")
        if (
            status in {QueueEntryStatus.WAITING, QueueEntryStatus.SERVING}
            and active_key in seen_active_users
        ):
            raise MigrationRecordError("DUPLICATE_ACTIVE_QUEUE_USER")
        joined_at = _parse_datetime(
            _required_value(data, "joined_at", "joinedAt", "joined_at"),
            "joined_at",
        )
        started_at = _optional_datetime(data, "started_at", "startedAt", "started_at")
        completed_at = _optional_datetime(
            data, "completed_at", "completedAt", "completed_at"
        )
        default_updated = completed_at or started_at or joined_at
        created_at, updated_at, transformations = _timestamps(
            data,
            existing=await _target_for_entry(session, previous, QueueEntry),
            created_fallback=joined_at,
            updated_fallback=default_updated,
        )
        hour_value = _source_value(data, "joinedHourUtc", "joined_hour_utc")
        weekday_value = _source_value(
            data, "joinedDayOfWeekUtc", "joined_day_of_week_utc"
        )
        if hour_value is None:
            hour_value = joined_at.hour
            transformations.append("JOINED_HOUR_DERIVED_FROM_JOINED_AT")
        if weekday_value is None:
            weekday_value = joined_at.weekday()
            transformations.append("JOINED_WEEKDAY_DERIVED_FROM_JOINED_AT")
        target = await _target_for_entry(session, previous, QueueEntry)
        if target is None:
            target = QueueEntry(queue_id=queue.id, user_id=user.id, token_number=token)
            session.add(target)
        target.queue_id = queue.id
        target.user_id = user.id
        target.token_number = token
        target.status = status
        target.estimated_wait_minutes = _integer(
            _source_value(
                data, "estimatedWaitMinutes", "estimated_wait_minutes", default=0
            ),
            "estimated_wait_minutes",
            minimum=0,
        )
        target.prediction_source = str(
            _source_value(
                data, "predictionSource", "prediction_source", default="fallback"
            )
        )
        target.joined_at = joined_at
        target.started_at = started_at
        target.completed_at = completed_at
        target.service_duration_seconds = (
            None
            if _source_value(data, "serviceDurationSeconds", "service_duration_seconds")
            is None
            else _integer(
                _source_value(
                    data, "serviceDurationSeconds", "service_duration_seconds"
                ),
                "service_duration_seconds",
                minimum=0,
            )
        )
        target.queue_load_at_join = _integer(
            _source_value(data, "queueLoadAtJoin", "queue_load_at_join", default=0),
            "queue_load_at_join",
            minimum=0,
        )
        target.estimated_service_minutes_at_join = _integer(
            _source_value(
                data,
                "estimatedServiceMinutesAtJoin",
                "estimated_service_minutes_at_join",
                default=5,
            ),
            "estimated_service_minutes_at_join",
            minimum=1,
        )
        target.joined_hour_utc = _integer(hour_value, "joined_hour_utc", minimum=0)
        target.joined_day_of_week_utc = _integer(
            weekday_value, "joined_day_of_week_utc", minimum=0
        )
        target.actual_wait_seconds = (
            None
            if _source_value(data, "actualWaitSeconds", "actual_wait_seconds") is None
            else _integer(
                _source_value(data, "actualWaitSeconds", "actual_wait_seconds"),
                "actual_wait_seconds",
                minimum=0,
            )
        )
        target.created_at = created_at
        target.updated_at = updated_at
        seen_tokens.add(token_key)
        if status in {QueueEntryStatus.WAITING, QueueEntryStatus.SERVING}:
            seen_active_users.add(active_key)
        return target, transformations

    records = sorted(
        _simple_records(db, "queue_entries"),
        key=lambda item: (item.source_collection, item.document_id),
    )
    for record in records:
        await _persist_record(
            session,
            record,
            "queue_entries",
            QueueEntry,
            map_entry,
            counts,
            "queue_entries",
        )


async def _migrate_queue_counters(
    session: AsyncSession,
    db: Any,
    queues: dict[str, Queue],
    counts: MigrationCounts,
) -> None:
    """Perform the migrate queue counters operation."""
    entry_counts: dict[UUID, dict[str, int]] = {}
    for queue in queues.values():
        imported_entries = list(
            await session.scalars(
                select(QueueEntry).where(QueueEntry.queue_id == queue.id)
            )
        )
        entry_counts[queue.id] = {
            "waiting": sum(
                item.status == QueueEntryStatus.WAITING for item in imported_entries
            ),
            "serving": sum(
                item.status == QueueEntryStatus.SERVING for item in imported_entries
            ),
            "max_token": max(
                (item.token_number for item in imported_entries), default=0
            ),
        }

    async def map_counter(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[QueueCounter, list[str]]:
        """Perform the map counter operation."""
        data = record.data
        queue_id = _source_value(
            data, "queueId", "queue_id", default=record.document_id
        )
        queue = _mapped_source_reference(queues, queue_id, "queue_counter_queue")
        source_last_token = _integer(
            _source_value(data, "lastTokenNumber", "last_token_number", default=0),
            "last_token_number",
            minimum=0,
        )
        source_active_count = _integer(
            _source_value(data, "activeCount", "active_count", default=0),
            "active_count",
            minimum=0,
        )
        stats = entry_counts[queue.id]
        target = await _target_for_entry(session, previous, QueueCounter)
        if target is None:
            target = await session.get(QueueCounter, queue.id)
        if target is None:
            target = QueueCounter(queue_id=queue.id)
            session.add(target)
        queue_updated = queue.updated_at
        counter_updated = _optional_datetime(
            data, "updated_at", "updatedAt", "updated_at", fallback=queue_updated
        )
        existing_counter = await _target_for_entry(session, previous, QueueCounter)
        if existing_counter is None:
            existing_counter = await session.get(QueueCounter, queue.id)
        created_at, updated_at, transformations = _timestamps(
            data,
            existing=existing_counter,
            created_fallback=queue.created_at,
            updated_fallback=counter_updated,
        )
        max_token = max(source_last_token, stats["max_token"])
        if max_token != source_last_token:
            transformations.append("LAST_TOKEN_ADVANCED_TO_PRESERVE_QUEUE_ORDER")
        actual_active = stats["waiting"] + stats["serving"]
        if actual_active != source_active_count:
            transformations.append("ACTIVE_COUNT_REBUILT_FROM_QUEUE_ENTRIES")
        target.queue_id = queue.id
        target.next_token = max_token + 1
        target.waiting_count = stats["waiting"]
        target.serving_count = stats["serving"]
        target.version = max(
            1,
            _integer(
                _source_value(data, "version", default=1), "counter_version", minimum=1
            ),
        )
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for record in sorted(
        _simple_records(db, "queue_counters"),
        key=lambda item: (item.source_collection, item.document_id),
    ):
        await _persist_record(
            session,
            record,
            "queue_counters",
            QueueCounter,
            map_counter,
            counts,
            "queue_counters",
        )

    source_queue_ids = {
        str(
            _source_value(
                record.data, "queueId", "queue_id", default=record.document_id
            )
        )
        for record in _simple_records(db, "queue_counters")
    }
    for source_queue_id, queue in sorted(queues.items()):
        stats = entry_counts[queue.id]
        if source_queue_id in source_queue_ids or not (
            stats["waiting"] or stats["serving"] or stats["max_token"]
        ):
            continue
        counter = await session.get(QueueCounter, queue.id)
        if counter is None:
            counter = QueueCounter(
                queue_id=queue.id,
                created_at=queue.created_at,
                updated_at=queue.updated_at,
            )
            session.add(counter)
        counter.next_token = stats["max_token"] + 1
        counter.waiting_count = stats["waiting"]
        counter.serving_count = stats["serving"]
        counter.updated_at = queue.updated_at
        await session.flush()
        derived_record = SourceRecord(
            entity="queue_counters",
            source_collection="derived_queue_counters",
            document_id=source_queue_id,
            data={"queueId": source_queue_id, "derivedFrom": "queue_entries"},
        )
        await _record_migration(
            session,
            derived_record,
            "queue_counters",
            counter,
            status="DERIVED",
            transformations=["COUNTER_DERIVED_FROM_QUEUE_ENTRIES"],
        )
        await session.commit()


def _parse_date(value: Any, field_name: str) -> date:
    """Parse date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise MigrationRecordError(f"INVALID_{field_name.upper()}") from exc
    raise MigrationRecordError(f"MISSING_OR_INVALID_{field_name.upper()}")


def _source_user_uid(data: dict[str, Any], *names: str) -> str:
    """Perform the source user uid operation."""
    value = _required_value(data, "user_uid", *names)
    return str(value)


async def _migrate_reports_and_content(
    session: AsyncSession,
    db: Any,
    campuses: dict[str, Campus],
    users: dict[str, User],
    counts: MigrationCounts,
) -> tuple[dict[str, LostFoundReport], dict[str, Event]]:
    """Perform the migrate reports and content operation."""

    async def map_report(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[LostFoundReport, list[str]]:
        """Perform the map report operation."""
        data = record.data
        campus = _mapped_source_reference(
            campuses, _source_value(data, "campusId", "campus_id"), "report_campus"
        )
        reporter = _mapped_source_reference(
            users,
            _source_value(data, "reporterUid", "reporterUserId", "reporter_user_id"),
            "reporter_user",
        )
        images = data.get("images", [])
        if not isinstance(images, list):
            raise MigrationRecordError("INVALID_EMBEDDED_IMAGE_LIST")
        target = await _target_for_entry(session, previous, LostFoundReport)
        if target is None:
            target = LostFoundReport(campus_id=campus.id, reporter_user_id=reporter.id)
            session.add(target)
        created_at, updated_at, transformations = _timestamps(
            data, existing=target if target.id else None
        )
        target.campus_id = campus.id
        target.reporter_user_id = reporter.id
        target.report_type = _enum(
            ReportType,
            _source_value(data, "reportType", "report_type", default="LOST"),
            "report_type",
        )
        target.item_title = str(
            _required_value(data, "item_title", "itemTitle", "item_title")
        ).strip()
        target.description = str(
            _required_value(data, "description", "description")
        ).strip()
        target.category = _enum(
            ReportCategory,
            _source_value(data, "category", default="OTHER"),
            "report_category",
        )
        target.location = str(_required_value(data, "location", "location")).strip()
        target.lost_found_date = _parse_date(
            _required_value(
                data, "lost_found_date", "lostFoundDate", "lost_found_date"
            ),
            "lost_found_date",
        )
        characteristics = _source_value(
            data, "itemCharacteristics", "item_characteristics", default={}
        )
        if not isinstance(characteristics, dict):
            raise MigrationRecordError("INVALID_ITEM_CHARACTERISTICS")
        target.item_characteristics = characteristics
        target.status = _enum(
            ReportStatus, _source_value(data, "status", default="OPEN"), "report_status"
        )
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    async def map_announcement(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[Announcement, list[str]]:
        """Perform the map announcement operation."""
        data = record.data
        campus = _mapped_source_reference(
            campuses,
            _source_value(data, "campusId", "campus_id"),
            "announcement_campus",
        )
        creator = _mapped_source_reference(
            users,
            _source_value(
                data,
                "createdBy",
                "createdByUid",
                "createdByUserId",
                "created_by_user_id",
            ),
            "announcement_creator",
        )
        target = await _target_for_entry(session, previous, Announcement)
        if target is None:
            target = Announcement(campus_id=campus.id, created_by_user_id=creator.id)
            session.add(target)
        created_at, updated_at, transformations = _timestamps(
            data, existing=target if target.id else None
        )
        target.campus_id = campus.id
        target.title = str(_required_value(data, "announcement_title", "title")).strip()
        target.body = str(
            _required_value(data, "announcement_body", "body", "message")
        ).strip()
        target.category = _enum(
            AnnouncementCategory,
            _source_value(data, "category", default="GENERAL"),
            "announcement_category",
        )
        target.priority = _enum(
            AnnouncementPriority,
            _source_value(data, "priority", default="NORMAL"),
            "announcement_priority",
        )
        target.target_roles = _role_list(
            _source_value(data, "targetRoles", "target_roles", default=["STUDENT"]),
            "target_roles",
        )
        target.status = _enum(
            AnnouncementStatus,
            _source_value(data, "status", default="DRAFT"),
            "announcement_status",
        )
        target.created_by_user_id = creator.id
        updated_by_uid = _source_value(
            data, "updatedBy", "updatedByUid", "updated_by_user_id"
        )
        updated_by = users.get(str(updated_by_uid)) if updated_by_uid else None
        if updated_by_uid and updated_by is None:
            raise MigrationRecordError("ANNOUNCEMENT_EDITOR_MAPPING_MISSING")
        target.updated_by_user_id = updated_by.id if updated_by else None
        target.published_at = _source_datetime_or_none(
            data, "publishedAt", "published_at"
        )
        target.expires_at = _source_datetime_or_none(data, "expiresAt", "expires_at")
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    async def map_event(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[Event, list[str]]:
        """Perform the map event operation."""
        data = record.data
        campus = _mapped_source_reference(
            campuses, _source_value(data, "campusId", "campus_id"), "event_campus"
        )
        creator = _mapped_source_reference(
            users,
            _source_value(
                data,
                "createdBy",
                "createdByUid",
                "createdByUserId",
                "created_by_user_id",
            ),
            "event_creator",
        )
        target = await _target_for_entry(session, previous, Event)
        if target is None:
            target = Event(campus_id=campus.id, created_by_user_id=creator.id)
            session.add(target)
        created_at, updated_at, transformations = _timestamps(
            data, existing=target if target.id else None
        )
        target.campus_id = campus.id
        target.title = str(_required_value(data, "event_title", "title")).strip()
        target.description = str(_source_value(data, "description", default=""))
        target.category = _enum(
            EventCategory,
            _source_value(data, "category", default="OTHER"),
            "event_category",
        )
        target.location = str(_source_value(data, "location", default=""))
        target.starts_at = _parse_datetime(
            _required_value(data, "starts_at", "startsAt", "starts_at"), "starts_at"
        )
        target.ends_at = _parse_datetime(
            _required_value(data, "ends_at", "endsAt", "ends_at"), "ends_at"
        )
        target.registration_deadline = _source_datetime_or_none(
            data, "registrationDeadline", "registration_deadline"
        )
        capacity = _source_value(data, "capacity")
        target.capacity = (
            None
            if capacity is None
            else _integer(capacity, "event_capacity", minimum=1)
        )
        target.registered_count = _integer(
            _source_value(data, "registeredCount", "registered_count", default=0),
            "registered_count",
            minimum=0,
        )
        target.target_roles = _role_list(
            _source_value(data, "targetRoles", "target_roles", default=["STUDENT"]),
            "target_roles",
        )
        target.status = _enum(
            EventStatus, _source_value(data, "status", default="DRAFT"), "event_status"
        )
        target.created_by_user_id = creator.id
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for record in _simple_records(db, "lost_found_reports"):
        await _persist_record(
            session,
            record,
            "lost_found_reports",
            LostFoundReport,
            map_report,
            counts,
            "lost_found",
        )
    for record in _simple_records(db, "announcements"):
        await _persist_record(
            session,
            record,
            "announcements",
            Announcement,
            map_announcement,
            counts,
            "announcements",
        )
    for record in _simple_records(db, "events"):
        await _persist_record(
            session, record, "events", Event, map_event, counts, "events"
        )
    reports = await _parent_targets(session, "lost_found_reports", LostFoundReport)
    events = await _parent_targets(session, "events", Event)
    return reports, events


async def _migrate_lost_found_children(
    session: AsyncSession,
    db: Any,
    reports: dict[str, LostFoundReport],
    users: dict[str, User],
    counts: MigrationCounts,
) -> None:
    """Perform the migrate lost found children operation."""
    campuses = await _parent_targets(session, "campuses", Campus)

    async def map_claim(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[LostFoundClaim, list[str]]:
        """Perform the map claim operation."""
        data = record.data
        report_id = str(_required_value(data, "report_id", "reportId", "report_id"))
        report = _mapped_source_reference(reports, report_id, "claim_report")
        claimant = _mapped_source_reference(
            users,
            _source_value(data, "claimantUid", "claimantUserId", "claimant_user_id"),
            "claimant_user",
        )
        campus = _mapped_source_reference(
            campuses, _source_value(data, "campusId", "campus_id"), "claim_campus"
        )
        if campus.id != report.campus_id:
            raise MigrationRecordError("CLAIM_CAMPUS_REPORT_MISMATCH")
        target = await _target_for_entry(session, previous, LostFoundClaim)
        if target is None:
            target = LostFoundClaim(
                report_id=report.id, claimant_user_id=claimant.id, campus_id=campus.id
            )
            session.add(target)
        created_at, updated_at, transformations = _timestamps(
            data, existing=target if target.id else None
        )
        evidence = _source_value(data, "evidence", default={})
        if not isinstance(evidence, dict):
            raise MigrationRecordError("INVALID_CLAIM_EVIDENCE")
        reviewer_uid = _source_value(
            data, "reviewerUid", "reviewerUserId", "reviewer_user_id"
        )
        reviewer = users.get(str(reviewer_uid)) if reviewer_uid else None
        if reviewer_uid and reviewer is None:
            raise MigrationRecordError("CLAIM_REVIEWER_MAPPING_MISSING")
        target.report_id = report.id
        target.claimant_user_id = claimant.id
        target.campus_id = campus.id
        target.message = str(_required_value(data, "claim_message", "message")).strip()
        target.evidence = evidence
        target.status = _enum(
            ClaimStatus,
            _source_value(data, "status", default="PENDING"),
            "claim_status",
        )
        target.reviewer_user_id = reviewer.id if reviewer else None
        target.review_note = _source_value(data, "reviewNote", "review_note")
        target.reviewed_at = _source_datetime_or_none(data, "reviewedAt", "reviewed_at")
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    async def map_match(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[LostFoundMatch, list[str]]:
        """Perform the map match operation."""
        data = record.data
        source_id = str(
            _required_value(
                data, "source_report_id", "sourceReportId", "source_report_id"
            )
        )
        candidate_id = str(
            _required_value(
                data, "candidate_report_id", "candidateReportId", "candidate_report_id"
            )
        )
        source = _mapped_source_reference(reports, source_id, "match_source_report")
        candidate = _mapped_source_reference(
            reports, candidate_id, "match_candidate_report"
        )
        if source.id == candidate.id or source.campus_id != candidate.campus_id:
            raise MigrationRecordError("INVALID_LOST_FOUND_MATCH_REFERENCE")
        matching_factors = _source_value(
            data, "matchingFactors", "matching_factors", default={}
        )
        if not isinstance(matching_factors, dict):
            raise MigrationRecordError("INVALID_MATCHING_FACTORS")
        score = _source_value(data, "similarityScore", "similarity_score")
        confidence = _source_value(data, "confidenceScore", "confidence_score")
        try:
            score = float(score)
            confidence = float(confidence)
        except (TypeError, ValueError) as exc:
            raise MigrationRecordError("INVALID_MATCH_SCORE") from exc
        if (
            not math.isfinite(score)
            or not math.isfinite(confidence)
            or not 0 <= score <= 1
            or not 0 <= confidence <= 1
        ):
            raise MigrationRecordError("INVALID_MATCH_SCORE")
        target = await _target_for_entry(session, previous, LostFoundMatch)
        if target is None:
            target = await session.scalar(
                select(LostFoundMatch).where(
                    LostFoundMatch.source_report_id == source.id,
                    LostFoundMatch.candidate_report_id == candidate.id,
                )
            )
        if target is None:
            target = LostFoundMatch(
                source_report_id=source.id, candidate_report_id=candidate.id
            )
            session.add(target)
        target.source_report_id = source.id
        target.candidate_report_id = candidate.id
        target.similarity_score = score
        target.confidence_score = confidence
        target.matching_factors = matching_factors
        target.explanation = str(_source_value(data, "explanation", default=""))
        created_at, updated_at, transformations = _timestamps(
            data, existing=target if target.id else None
        )
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    async def map_image(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[LostFoundImage, list[str]]:
        """Perform the map image operation."""
        data = record.data
        report = _mapped_source_reference(
            reports, data.get("__report_id"), "image_report"
        )
        file_id = str(_required_value(data, "provider_file_id", "file_id", "fileId"))
        mime_type = str(_required_value(data, "mime_type", "mime_type", "mimeType"))
        file_size = _integer(
            _required_value(data, "file_size", "file_size", "fileSize"),
            "file_size",
            minimum=0,
        )
        uploader_uid = _source_value(data, "uploaded_by", "uploadedBy")
        uploader = users.get(str(uploader_uid)) if uploader_uid else None
        if uploader_uid and uploader is None:
            raise MigrationRecordError("IMAGE_UPLOADER_MAPPING_MISSING")
        uploaded_at = _optional_datetime(
            data, "uploaded_at", "uploaded_at", "uploadedAt", fallback=report.created_at
        )
        target = await _target_for_entry(session, previous, LostFoundImage)
        if target is None:
            target = await session.scalar(
                select(LostFoundImage).where(
                    LostFoundImage.report_id == report.id,
                    LostFoundImage.source_image_id
                    == str(
                        _source_value(
                            data,
                            "image_id",
                            default=record.document_id.rsplit("/", 1)[-1],
                        )
                    ),
                )
            )
        if target is None:
            target = LostFoundImage(
                report_id=report.id,
                provider_file_id=file_id,
                mime_type=mime_type,
                file_size=file_size,
            )
            session.add(target)
        source_url = _source_value(data, "url", "sourceUrl")
        transformations: list[str] = []
        if source_url:
            if not isinstance(source_url, str):
                raise MigrationRecordError("INVALID_IMAGE_URL")
            parsed_url = urlsplit(source_url)
            if parsed_url.query or parsed_url.fragment:
                source_url = urlunsplit(
                    (parsed_url.scheme, parsed_url.netloc, parsed_url.path, "", "")
                )
                transformations.append("IMAGE_URL_QUERY_AND_FRAGMENT_REMOVED")
        target.report_id = report.id
        target.provider_file_id = file_id
        target.provider_file_path = _source_value(data, "file_path", "filePath")
        target.mime_type = mime_type
        target.file_size = file_size
        target.source_image_id = str(
            _source_value(
                data, "image_id", default=record.document_id.rsplit("/", 1)[-1]
            )
        )
        target.source_file_name = _source_value(data, "file_name", "fileName")
        target.source_url = source_url
        target.uploaded_by_user_id = uploader.id if uploader else None
        target.uploaded_at = uploaded_at
        target.created_at = uploaded_at
        target.updated_at = uploaded_at
        if not _source_value(data, "uploaded_at", "uploadedAt"):
            transformations.append("IMAGE_TIMESTAMP_DERIVED_FROM_REPORT")
        return target, transformations

    for record in _simple_records(db, "lost_found_claims"):
        await _persist_record(
            session,
            record,
            "lost_found_claims",
            LostFoundClaim,
            map_claim,
            counts,
            "lost_found_claims",
        )
    for record in _simple_records(db, "lost_found_matches"):
        await _persist_record(
            session,
            record,
            "lost_found_matches",
            LostFoundMatch,
            map_match,
            counts,
            "lost_found_matches",
        )
    for record in _image_records(db):
        await _persist_record(
            session,
            record,
            "lost_found_images",
            LostFoundImage,
            map_image,
            counts,
            "lost_found_images",
        )


async def _migrate_event_registrations(
    session: AsyncSession,
    db: Any,
    events: dict[str, Event],
    campuses: dict[str, Campus],
    users: dict[str, User],
    counts: MigrationCounts,
) -> None:
    """Perform the migrate event registrations operation."""

    async def map_registration(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[EventRegistration, list[str]]:
        """Perform the map registration operation."""
        data = record.data
        event = _mapped_source_reference(
            events, data.get("__event_id"), "registration_event"
        )
        user = _mapped_source_reference(
            users, data.get("__user_uid"), "registration_user"
        )
        source_campus = _source_value(data, "campusId", "campus_id")
        if source_campus is not None:
            source_campus_obj = campuses.get(str(source_campus))
            if source_campus_obj is None or source_campus_obj.id != event.campus_id:
                raise MigrationRecordError("REGISTRATION_CAMPUS_EVENT_MISMATCH")
        registered_at = _parse_datetime(
            _required_value(data, "registered_at", "registeredAt", "registered_at"),
            "registered_at",
        )
        cancelled_at = _optional_datetime(
            data, "cancelled_at", "cancelledAt", "cancelled_at"
        )
        status = str(_source_value(data, "status", default="ACTIVE")).upper()
        if status in {"CANCELLED", "CANCELED"} and cancelled_at is None:
            raise MigrationRecordError("CANCELLED_REGISTRATION_MISSING_TIMESTAMP")
        target = await _target_for_entry(session, previous, EventRegistration)
        if target is None:
            target = await session.scalar(
                select(EventRegistration).where(
                    EventRegistration.event_id == event.id,
                    EventRegistration.user_id == user.id,
                )
            )
        if target is None:
            target = EventRegistration(
                event_id=event.id, user_id=user.id, registered_at=registered_at
            )
            session.add(target)
        created_at, updated_at, transformations = _timestamps(
            data,
            existing=target if target.id else None,
            created_fallback=registered_at,
            updated_fallback=cancelled_at or registered_at,
        )
        target.event_id = event.id
        target.user_id = user.id
        target.registered_at = registered_at
        target.cancelled_at = cancelled_at
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for record in _event_registration_records(db):
        await _persist_record(
            session,
            record,
            "event_registrations",
            EventRegistration,
            map_registration,
            counts,
            "event_registrations",
        )

    for event_id, event in events.items():
        actual_count = await session.scalar(
            select(func.count(EventRegistration.id)).where(
                EventRegistration.event_id == event.id,
                EventRegistration.cancelled_at.is_(None),
            )
        )
        if event.registered_count != actual_count:
            event.registered_count = actual_count
            entry = await _migration_entry(session, "events", event_id)
            if entry is not None:
                transformations = list(entry.transformations or [])
                transformations.append("REGISTERED_COUNT_REBUILT_FROM_REGISTRATIONS")
                entry.transformations = sorted(set(transformations))
                entry.target_checksum = _target_checksum(event)
            await session.commit()


async def _migrate_notifications(
    session: AsyncSession,
    db: Any,
    users: dict[str, User],
    counts: MigrationCounts,
) -> tuple[
    dict[str, Notification], dict[str, NotificationOutbox], dict[str, UserDevice]
]:
    """Perform the migrate notifications operation."""

    async def map_notification(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[Notification, list[str]]:
        """Perform the map notification operation."""
        data = record.data
        user = _mapped_source_reference(
            users,
            _source_value(
                data, "userUid", "userId", "user_id", default=record.document_id
            ),
            "notification_user",
        )
        payload = _source_value(data, "data", default={})
        if not isinstance(payload, dict):
            raise MigrationRecordError("INVALID_NOTIFICATION_DATA")
        created_at, updated_at, transformations = _timestamps(
            data,
            existing=await _target_for_entry(session, previous, Notification),
            updated_fallback=_source_datetime_or_none(data, "updatedAt", "updated_at"),
        )
        target = await _target_for_entry(session, previous, Notification)
        if target is None:
            target = Notification(user_id=user.id, event_key="pending")
            session.add(target)
        target.user_id = user.id
        target.type = _enum(
            NotificationType,
            _source_value(data, "type", default="SYSTEM"),
            "notification_type",
        )
        target.title = str(_required_value(data, "notification_title", "title"))
        target.body = str(_source_value(data, "body", default=""))
        target.event_key = (
            "firestore-migration:"
            f"{_checksum([record.source_collection, record.document_id])}"
        )
        target.data = payload
        target.is_read = _boolean(
            _source_value(data, "isRead", "is_read", default=False), "is_read"
        )
        target.read_at = _source_datetime_or_none(data, "readAt", "read_at")
        target.created_at = created_at
        target.updated_at = updated_at
        if target.is_read and target.read_at is None:
            transformations.append("READ_STATE_PRESERVED_WITHOUT_READ_AT")
        return target, transformations

    async def map_preferences(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[NotificationPreferences, list[str]]:
        """Perform the map preferences operation."""
        data = record.data
        user = _mapped_source_reference(
            users,
            _source_value(
                data, "userId", "userUid", "user_id", default=record.document_id
            ),
            "preferences_user",
        )
        enabled_types = _source_value(data, "enabledTypes", "enabled_types", default={})
        if not isinstance(enabled_types, dict) or any(
            not isinstance(value, bool) for value in enabled_types.values()
        ):
            raise MigrationRecordError("INVALID_NOTIFICATION_PREFERENCES")
        updated_at = _parse_datetime(
            _required_value(data, "preferences_updated_at", "updatedAt", "updated_at"),
            "preferences_updated_at",
        )
        target = await _target_for_entry(session, previous, NotificationPreferences)
        if target is None:
            target = await session.scalar(
                select(NotificationPreferences).where(
                    NotificationPreferences.user_id == user.id
                )
            )
        if target is None:
            target = NotificationPreferences(user_id=user.id)
            session.add(target)
        target.user_id = user.id
        target.push_enabled = _boolean(
            _source_value(data, "pushEnabled", "push_enabled", default=True),
            "push_enabled",
        )
        target.enabled_types = enabled_types
        target.created_at = _optional_datetime(
            data, "created_at", "createdAt", "created_at", fallback=updated_at
        )
        target.updated_at = updated_at
        transformations = []
        if _source_value(data, "createdAt", "created_at") is None:
            transformations.append("CREATED_AT_DERIVED_FROM_UPDATED_AT")
        return target, transformations

    async def map_device(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[UserDevice, list[str]]:
        """Perform the map device operation."""
        data = record.data
        user = _mapped_source_reference(
            users,
            _source_value(data, "userId", "userUid", "user_id"),
            "device_user",
        )
        raw_token = _source_value(data, "token")
        encrypted_source = _source_value(data, "encryptedToken", "encrypted_token")
        if raw_token is None and encrypted_source is None:
            raise MigrationRecordError("DEVICE_TOKEN_MISSING")
        try:
            token = (
                raw_token
                if raw_token is not None
                else decrypt_device_token(str(encrypted_source))
            )
            encrypted = encrypt_device_token(token)
        except DeviceTokenEncryptionError as exc:
            raise MigrationRecordError(
                "DEVICE_TOKEN_ENCRYPTION_UNAVAILABLE_OR_INVALID"
            ) from exc
        token_hash = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
        source_hash = _source_value(data, "tokenHash", "token_hash")
        if source_hash and source_hash != token_hash:
            raise MigrationRecordError("DEVICE_TOKEN_HASH_MISMATCH")
        target = await _target_for_entry(session, previous, UserDevice)
        if target is None:
            target = await session.scalar(
                select(UserDevice).where(UserDevice.token_hash == token_hash)
            )
        if target is None:
            target = UserDevice(
                user_id=user.id, token_hash=token_hash, platform=DevicePlatform.WEB
            )
            session.add(target)
        created_at, updated_at, transformations = _timestamps(
            data, existing=target if target.id else None
        )
        target.user_id = user.id
        target.token_hash = token_hash
        target.encrypted_token = encrypted
        target.platform = _enum(
            DevicePlatform,
            _source_value(data, "platform", default="WEB"),
            "device_platform",
        )
        target.is_active = _boolean(
            _source_value(data, "isActive", "is_active", default=True),
            "device_is_active",
        )
        target.last_seen_at = _optional_datetime(
            data, "last_seen_at", "lastSeenAt", "last_seen_at", fallback=updated_at
        )
        target.created_at = created_at
        target.updated_at = updated_at
        if raw_token is not None:
            transformations.append("PLAINTEXT_DEVICE_TOKEN_ENCRYPTED")
        else:
            transformations.append("DEVICE_TOKEN_DECRYPTED_AND_REENCRYPTED")
        return target, transformations

    for record in _simple_records(db, "notifications"):
        await _persist_record(
            session,
            record,
            "notifications",
            Notification,
            map_notification,
            counts,
            "notifications",
        )
    for record in _simple_records(db, "notification_preferences"):
        await _persist_record(
            session,
            record,
            "notification_preferences",
            NotificationPreferences,
            map_preferences,
            counts,
            "notification_preferences",
        )
    for record in _simple_records(db, "user_devices"):
        await _persist_record(
            session,
            record,
            "user_devices",
            UserDevice,
            map_device,
            counts,
            "user_devices",
        )

    notifications = await _parent_targets(session, "notifications", Notification)
    devices = await _parent_targets(session, "user_devices", UserDevice)

    async def map_outbox(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[NotificationOutbox, list[str]]:
        """Perform the map outbox operation."""
        data = record.data
        source_notification_id = _source_value(
            data, "notificationId", "notification_id", default=record.document_id
        )
        notification = _mapped_source_reference(
            notifications, source_notification_id, "outbox_notification"
        )
        source_status = str(_source_value(data, "status", default="PENDING")).upper()
        if source_status not in {
            "PENDING",
            "PROCESSING",
            "SENT",
            "FAILED",
            "SUPPRESSED",
        }:
            raise MigrationRecordError("INVALID_OUTBOX_STATUS")
        status = source_status
        created_at, updated_at, transformations = _timestamps(
            data,
            existing=await _target_for_entry(session, previous, NotificationOutbox),
        )
        next_attempt = _source_datetime_or_none(
            data, "nextAttemptAt", "next_attempt_at"
        )
        if next_attempt is None:
            next_attempt = created_at
            transformations.append("NEXT_ATTEMPT_AT_DERIVED_FROM_CREATED_AT")
        claimed_at = _source_datetime_or_none(data, "claimedAt", "claimed_at")
        sent_at = _source_datetime_or_none(data, "sentAt", "sent_at")
        claimed_by = None
        fence_token = _integer(
            _source_value(data, "fenceToken", "fence_token", default=0),
            "fence_token",
            minimum=0,
        )
        if status == "PROCESSING":
            status = "PENDING"
            claimed_at = None
            transformations.append("PROCESSING_OUTBOX_REQUEUED_FOR_POSTGRES")
            if _source_value(data, "claimToken", "claim_token"):
                transformations.append("SOURCE_CLAIM_TOKEN_NOT_TRANSFERRED")
        elif status == "PENDING" and (
            claimed_at is not None or _source_value(data, "claimToken", "claim_token")
        ):
            claimed_at = None
            transformations.append("STALE_OUTBOX_CLAIM_METADATA_CLEARED")
            if _source_value(data, "claimToken", "claim_token"):
                transformations.append("SOURCE_CLAIM_TOKEN_NOT_TRANSFERRED")
        target = await _target_for_entry(session, previous, NotificationOutbox)
        if target is None:
            target = await session.scalar(
                select(NotificationOutbox).where(
                    NotificationOutbox.notification_id == notification.id
                )
            )
        if target is None:
            target = NotificationOutbox(
                notification_id=notification.id, next_attempt_at=next_attempt
            )
            session.add(target)
        target.notification_id = notification.id
        target.status = status
        target.attempts = _integer(
            _source_value(data, "attempts", default=0), "outbox_attempts", minimum=0
        )
        target.max_attempts = _integer(
            _source_value(
                data,
                "maxAttempts",
                "max_attempts",
                default=get_settings().NOTIFICATION_OUTBOX_MAX_ATTEMPTS,
            ),
            "outbox_max_attempts",
            minimum=1,
        )
        target.next_attempt_at = next_attempt
        target.claimed_at = claimed_at
        target.claimed_by = claimed_by
        target.fence_token = fence_token
        target.last_error_code = _source_value(
            data, "lastErrorCode", "failureCode", "last_error_code"
        )
        target.sent_at = sent_at
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for record in _simple_records(db, "notification_outbox"):
        await _persist_record(
            session,
            record,
            "notification_outbox",
            NotificationOutbox,
            map_outbox,
            counts,
            "notification_outbox",
        )

    outboxes = await _parent_targets(
        session, "notification_outbox", NotificationOutbox
    )
    device_ids = {
        record.document_id: devices.get(record.document_id)
        for record in _simple_records(db, "user_devices")
    }

    async def map_delivery(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[NotificationDelivery, list[str]]:
        """Perform the map delivery operation."""
        data = record.data
        source_notification_id = _required_value(
            data, "delivery_notification_id", "notificationId", "notification_id"
        )
        outbox = outboxes.get(str(source_notification_id))
        if outbox is None:
            raise MigrationRecordError("DELIVERY_OUTBOX_MAPPING_MISSING")
        source_device_id = _required_value(
            data, "delivery_device_id", "deviceId", "device_id"
        )
        device = device_ids.get(str(source_device_id))
        if device is None:
            raise MigrationRecordError("DELIVERY_DEVICE_MAPPING_MISSING")
        target = await _target_for_entry(session, previous, NotificationDelivery)
        if target is None:
            target = await session.scalar(
                select(NotificationDelivery).where(
                    NotificationDelivery.outbox_id == outbox.id,
                    NotificationDelivery.device_id == device.id,
                )
            )
        if target is None:
            target = NotificationDelivery(
                outbox_id=outbox.id,
                status="ATTEMPTED",
                attempted_at=datetime.now(timezone.utc),
            )
            session.add(target)
        status = str(_required_value(data, "delivery_status", "status")).upper()
        attempted_at = _optional_datetime(
            data,
            "attempted_at",
            "attemptedAt",
            "attempted_at",
            fallback=_source_datetime_or_none(data, "updatedAt", "updated_at"),
        )
        if attempted_at is None:
            raise MigrationRecordError("DELIVERY_ATTEMPT_TIMESTAMP_MISSING")
        created_at, updated_at, transformations = _timestamps(
            data,
            existing=target if target.id else None,
            created_fallback=attempted_at,
            updated_fallback=attempted_at,
        )
        target.outbox_id = outbox.id
        target.device_id = device.id
        target.status = status
        target.provider_status = _source_value(
            data, "providerStatus", "provider_status"
        )
        target.provider_message_id = _source_value(
            data, "providerMessageId", "provider_message_id"
        )
        target.notification_type = _source_value(
            data, "notificationType", "notification_type"
        )
        target.error_code = _source_value(
            data, "failureCode", "errorCode", "error_code"
        )
        target.attempted_at = attempted_at
        target.sent_at = _source_datetime_or_none(data, "sentAt", "sent_at")
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for record in _simple_records(db, "notification_deliveries"):
        await _persist_record(
            session,
            record,
            "notification_deliveries",
            NotificationDelivery,
            map_delivery,
            counts,
            "notification_deliveries",
        )


def _audit_entity_reference(
    entity: str,
    data: dict[str, Any],
) -> tuple[str, str, str]:
    """Perform the audit entity reference operation."""
    if entity in {"audit_logs", "campus_assignment_audit"}:
        return (
            "users",
            str(_required_value(data, "audit_target_uid", "targetUid", "target_uid")),
            "user",
        )
    if entity == "queue_audit_logs":
        return (
            "queues",
            str(_required_value(data, "audit_queue_id", "queueId", "queue_id")),
            "queue",
        )
    if entity == "lost_found_audit_logs":
        claim_id = _source_value(data, "claimId", "claim_id")
        if claim_id:
            return "lost_found_claims", str(claim_id), "lost_found_claim"
        return (
            "lost_found_reports",
            str(_required_value(data, "audit_report_id", "reportId", "report_id")),
            "lost_found_report",
        )
    if entity == "event_audit_logs":
        return (
            "events",
            str(_required_value(data, "audit_event_id", "eventId", "event_id")),
            "event",
        )
    if entity == "announcement_audit_logs":
        return (
            "announcements",
            str(
                _required_value(
                    data, "audit_announcement_id", "announcementId", "announcement_id"
                )
            ),
            "announcement",
        )
    raise MigrationRecordError("UNSUPPORTED_AUDIT_COLLECTION")


def resolve_audit_entity_reference(
    entity: str,
    data: dict[str, Any],
) -> tuple[str, str, str]:
    """Resolve the source relationship encoded by an audit-log document."""
    return _audit_entity_reference(entity, data)


async def _migrate_audit_logs(
    session: AsyncSession,
    db: Any,
    counts: MigrationCounts,
) -> None:
    """Perform the migrate audit logs operation."""
    mappings = {
        "campuses": await _parent_targets(session, "campuses", Campus),
        "users": await _parent_targets(session, "users", User),
        "queues": await _parent_targets(session, "queues", Queue),
        "lost_found_reports": await _parent_targets(
            session, "lost_found_reports", LostFoundReport
        ),
        "lost_found_claims": await _parent_targets(
            session, "lost_found_claims", LostFoundClaim
        ),
        "announcements": await _parent_targets(
            session, "announcements", Announcement
        ),
        "events": await _parent_targets(session, "events", Event),
    }

    async def map_audit_log(
        record: SourceRecord,
        previous: FirestoreMigrationDocument | None,
    ) -> tuple[AuditLog, list[str]]:
        """Perform the map audit log operation."""
        data = record.data
        relation_entity, source_entity_id, entity_type = _audit_entity_reference(
            record.entity,
            data,
        )
        related = mappings[relation_entity].get(source_entity_id)
        actor_uid = _source_value(data, "actorUid", "actor_uid", "uploaderUid")
        actor = mappings["users"].get(str(actor_uid)) if actor_uid else None
        source_campus_id = _source_value(data, "campusId", "campus_id")
        related_campus_id = getattr(related, "campus_id", None)
        campus = (
            mappings["campuses"].get(str(source_campus_id))
            if source_campus_id
            else next(
                (
                    candidate
                    for candidate in mappings["campuses"].values()
                    if candidate.id == related_campus_id
                ),
                None,
            )
        )
        created_at = _parse_datetime(
            _required_value(data, "audit_created_at", "createdAt", "created_at"),
            "audit_created_at",
        )
        source_updated_at = (
            _source_datetime_or_none(
                data,
                "updatedAt",
                "updated_at",
            )
            or record.source_update_time
        )
        transformations: list[str] = []
        if source_updated_at is None:
            updated_at = created_at
            transformations.append("AUDIT_UPDATED_AT_DERIVED_FROM_CREATED_AT")
        else:
            updated_at = _parse_datetime(source_updated_at, "audit_updated_at")
        if related is None:
            transformations.append("AUDIT_ENTITY_REFERENCE_PRESERVED_UNRESOLVED")
        if actor_uid and actor is None:
            transformations.append("AUDIT_ACTOR_REFERENCE_PRESERVED_UNRESOLVED")
        if source_campus_id and campus is None:
            transformations.append("AUDIT_CAMPUS_REFERENCE_PRESERVED_UNRESOLVED")

        target = await _target_for_entry(session, previous, AuditLog)
        if target is None:
            target = await session.scalar(
                select(AuditLog).where(
                    AuditLog.source_collection == record.source_collection,
                    AuditLog.source_document_id == record.document_id,
                )
            )
        if target is None:
            target = AuditLog(
                action="PENDING",
                entity_type=entity_type,
                entity_id=source_entity_id,
                details={},
            )
            session.add(target)
        target.source_collection = record.source_collection
        target.source_document_id = record.document_id
        target.actor_user_id = actor.id if actor else None
        target.action = str(_required_value(data, "audit_action", "action"))
        target.entity_type = entity_type
        target.entity_id = str(related.id) if related else source_entity_id
        target.campus_id = campus.id if campus else None
        target.request_id = _source_value(data, "requestId", "request_id")
        target.details = _json_document(data)
        target.created_at = created_at
        target.updated_at = updated_at
        return target, transformations

    for entity in (
        "audit_logs",
        "campus_assignment_audit",
        "queue_audit_logs",
        "lost_found_audit_logs",
        "event_audit_logs",
        "announcement_audit_logs",
    ):
        for record in _simple_records(db, entity):
            await _persist_record(
                session,
                record,
                AuditLog.__tablename__,
                AuditLog,
                map_audit_log,
                counts,
                "audit_logs",
            )


async def reconcile_domain_documents(
    session: AsyncSession,
    db: Any,
) -> MigrationCounts:
    """Perform the reconcile domain documents operation."""
    counts = MigrationCounts()
    queues, campuses, users = await _migrate_queues(session, db, counts)
    campuses = await _parent_targets(session, "campuses", Campus)
    await _migrate_queue_entries(session, db, queues, campuses, users, counts)
    await _migrate_queue_counters(session, db, queues, counts)

    reports, events = await _migrate_reports_and_content(
        session, db, campuses, users, counts
    )
    await _migrate_lost_found_children(session, db, reports, users, counts)
    await _migrate_event_registrations(session, db, events, campuses, users, counts)

    await _migrate_notifications(session, db, users, counts)
    await _migrate_audit_logs(session, db, counts)
    await session.commit()
    return counts


def _redacted_id(value: str) -> str:
    """Perform the redacted id operation."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def redact_migration_identifier(value: str) -> str:
    """Hash a source identifier for safe audit and reconciliation output."""
    return _redacted_id(value)


def _duplicate_source_keys(entity: str, record: SourceRecord) -> list[tuple[str, str]]:
    """Perform the duplicate source keys operation."""
    data = record.data
    if entity == "campuses":
        value = _source_value(data, "code")
        return [("campus_code", str(value).strip().lower())] if value else []
    if entity == "users":
        value = _email_if_valid(_source_value(data, "email"))
        return [("email", value)] if value else []
    if entity == "queue_counters":
        value = _source_value(data, "queueId", "queue_id", default=record.document_id)
        return [("queue_id", str(value))]
    if entity == "queue_entries":
        queue_id = _source_value(data, "queueId", "queue_id")
        token = _source_value(data, "tokenNumber", "token_number")
        keys = []
        if queue_id is not None and token is not None:
            keys.append(("queue_token", f"{queue_id}:{token}"))
        status = str(_source_value(data, "status", default="WAITING")).upper()
        user_id = _source_value(data, "studentUid", "userUid", "userId", "user_id")
        if (
            queue_id is not None
            and user_id is not None
            and status in {"WAITING", "SERVING"}
        ):
            keys.append(("active_queue_user", f"{queue_id}:{user_id}"))
        return keys
    if entity == "lost_found_claims":
        status = str(_source_value(data, "status", default="PENDING")).upper()
        if status in {"PENDING", "DISPUTED"}:
            return [
                (
                    "active_claim",
                    f"{_source_value(data, 'reportId')}:{_source_value(data, 'claimantUid')}",
                )
            ]
    if entity == "lost_found_matches":
        return [
            (
                "match_pair",
                (
                    f"{_source_value(data, 'sourceReportId')}:"
                    f"{_source_value(data, 'candidateReportId')}"
                ),
            )
        ]
    if entity == "lost_found_images":
        file_id = _source_value(data, "file_id", "fileId")
        return [("provider_file_id", str(file_id))] if file_id else []
    if entity == "event_registrations":
        return [("event_user", record.document_id)]
    if entity == "notification_preferences":
        return [
            (
                "preferences_user",
                str(
                    _source_value(data, "userId", "user_id", default=record.document_id)
                ),
            )
        ]
    if entity == "user_devices":
        token_hash = _source_value(
            data, "tokenHash", "token_hash", default=record.document_id
        )
        return [("device_token_hash", str(token_hash))]
    if entity == "notification_outbox":
        return [
            (
                "outbox_notification",
                str(
                    _source_value(
                        data,
                        "notificationId",
                        "notification_id",
                        default=record.document_id,
                    )
                ),
            )
        ]
    if entity == "notification_deliveries":
        return [
            (
                "delivery_pair",
                f"{_source_value(data, 'notificationId')}:{_source_value(data, 'deviceId')}",
            )
        ]
    return []


def _timestamp_mismatches(entity: str, record: SourceRecord, target: Any) -> list[str]:
    """Perform the timestamp mismatches operation."""
    if entity in {
        "campuses",
        "users",
        "queues",
        "lost_found_reports",
        "announcements",
        "events",
        "notifications",
    }:
        timestamp_fields = [
            (("createdAt", "created_at"), "created_at"),
            (("updatedAt", "updated_at"), "updated_at"),
        ]
    elif entity == "queue_entries":
        timestamp_fields = [
            (("joinedAt", "joined_at"), "joined_at"),
            (("startedAt", "started_at"), "started_at"),
            (("completedAt", "completed_at"), "completed_at"),
        ]
    elif entity == "queue_counters":
        timestamp_fields = [(("updatedAt", "updated_at"), "updated_at")]
    elif entity == "lost_found_claims":
        timestamp_fields = [
            (("createdAt", "created_at"), "created_at"),
            (("updatedAt", "updated_at"), "updated_at"),
            (("reviewedAt", "reviewed_at"), "reviewed_at"),
        ]
    elif entity == "lost_found_images":
        timestamp_fields = [(("uploaded_at", "uploadedAt"), "uploaded_at")]
    elif entity == "event_registrations":
        timestamp_fields = [
            (("registeredAt", "registered_at"), "registered_at"),
            (("cancelledAt", "cancelled_at"), "cancelled_at"),
        ]
    elif entity == "notification_preferences":
        timestamp_fields = [(("updatedAt", "updated_at"), "updated_at")]
    elif entity == "user_devices":
        timestamp_fields = [
            (("createdAt", "created_at"), "created_at"),
            (("updatedAt", "updated_at"), "updated_at"),
            (("lastSeenAt", "last_seen_at"), "last_seen_at"),
        ]
    elif entity == "notification_outbox":
        timestamp_fields = [
            (("createdAt", "created_at"), "created_at"),
            (("updatedAt", "updated_at"), "updated_at"),
            (("nextAttemptAt", "next_attempt_at"), "next_attempt_at"),
            (("claimedAt", "claimed_at"), "claimed_at"),
            (("sentAt", "sent_at"), "sent_at"),
        ]
    elif entity == "notification_deliveries":
        timestamp_fields = [
            (("attemptedAt", "attempted_at"), "attempted_at"),
            (("sentAt", "sent_at"), "sent_at"),
        ]
    elif entity in AUDIT_LOG_ENTITIES:
        timestamp_fields = [
            (("createdAt", "created_at"), "created_at"),
        ]
        if (
            _source_value(record.data, "updatedAt", "updated_at") is not None
            or record.source_update_time is not None
        ):
            timestamp_fields.append((("updatedAt", "updated_at"), "updated_at"))
    else:
        timestamp_fields = []
    mismatches: list[str] = []
    for source_names, target_name in timestamp_fields:
        source_value = _source_value(record.data, *source_names)
        if target_name == "updated_at" and source_value is None:
            source_value = record.source_update_time
        if source_value is None:
            continue
        try:
            expected = _parse_datetime(source_value, target_name)
        except MigrationRecordError:
            mismatches.append(target_name)
            continue
        actual = getattr(target, target_name, None)
        if actual is None or _parse_datetime(actual, target_name) != expected:
            source_status = str(
                _source_value(record.data, "status", default="PENDING")
            ).upper()
            if (
                entity == "notification_outbox"
                and target_name == "claimed_at"
                and target.status == "PENDING"
                and (
                    source_status == "PROCESSING"
                    or (
                        source_status == "PENDING"
                        and (
                            _source_value(record.data, "claimedAt", "claimed_at")
                            is not None
                            or _source_value(record.data, "claimToken", "claim_token")
                        )
                    )
                )
            ):
                continue
            mismatches.append(target_name)
    if entity == "notifications":
        source_read = _source_value(record.data, "isRead", "is_read")
        if source_read is not None and target.is_read != source_read:
            mismatches.append("is_read")
        source_read_at = _source_value(record.data, "readAt", "read_at")
        if source_read_at is not None:
            try:
                expected_read_at = _parse_datetime(source_read_at, "read_at")
            except MigrationRecordError:
                mismatches.append("read_at")
            else:
                if (
                    target.read_at is None
                    or _parse_datetime(target.read_at, "read_at") != expected_read_at
                ):
                    mismatches.append("read_at")
    return mismatches


def _relationship_mismatches(
    entity: str,
    record: SourceRecord,
    target: Any,
    mappings: dict[str, dict[str, Any]],
) -> list[str]:
    """Perform the relationship mismatches operation."""
    data = record.data
    refs: list[tuple[str, str, Any]] = []
    mismatches: list[str] = []
    if entity == "users":
        campus_id = _source_value(data, "campusId", "campus_id")
        if campus_id is not None:
            refs.append(("campuses", str(campus_id), target.campus_id))
    elif entity == "queues":
        refs.append(
            (
                "campuses",
                str(_source_value(data, "campusId", "campus_id")),
                target.campus_id,
            )
        )
    elif entity == "queue_entries":
        refs.extend(
            [
                (
                    "queues",
                    str(_source_value(data, "queueId", "queue_id")),
                    target.queue_id,
                ),
                (
                    "users",
                    str(
                        _source_value(
                            data, "studentUid", "userUid", "userId", "user_id"
                        )
                    ),
                    target.user_id,
                ),
            ]
        )
        campus_id = _source_value(data, "campusId", "campus_id")
        if campus_id is not None:
            source_campus = mappings.get("campuses", {}).get(str(campus_id))
            source_queue = mappings.get("queues", {}).get(
                str(_source_value(data, "queueId", "queue_id"))
            )
            if (
                source_campus is None
                or source_queue is None
                or source_campus.id != source_queue.campus_id
            ):
                mismatches.append("queue_entry_campus_reference")
    elif entity == "queue_counters":
        queue_id = str(
            _source_value(data, "queueId", "queue_id", default=record.document_id)
        )
        refs.append(("queues", queue_id, target.queue_id))
    elif entity == "lost_found_reports":
        refs.extend(
            [
                (
                    "campuses",
                    str(_source_value(data, "campusId", "campus_id")),
                    target.campus_id,
                ),
                (
                    "users",
                    str(
                        _source_value(
                            data, "reporterUid", "reporterUserId", "reporter_user_id"
                        )
                    ),
                    target.reporter_user_id,
                ),
            ]
        )
    elif entity == "lost_found_images":
        refs.append(
            ("lost_found_reports", str(data.get("__report_id")), target.report_id)
        )
        uploader = _source_value(data, "uploaded_by", "uploadedBy")
        if uploader:
            refs.append(("users", str(uploader), target.uploaded_by_user_id))
    elif entity == "lost_found_claims":
        refs.extend(
            [
                (
                    "lost_found_reports",
                    str(_source_value(data, "reportId", "report_id")),
                    target.report_id,
                ),
                (
                    "users",
                    str(
                        _source_value(
                            data, "claimantUid", "claimantUserId", "claimant_user_id"
                        )
                    ),
                    target.claimant_user_id,
                ),
                (
                    "campuses",
                    str(_source_value(data, "campusId", "campus_id")),
                    target.campus_id,
                ),
            ]
        )
        reviewer = _source_value(
            data, "reviewerUid", "reviewerUserId", "reviewer_user_id"
        )
        if reviewer:
            refs.append(("users", str(reviewer), target.reviewer_user_id))
    elif entity == "lost_found_matches":
        refs.extend(
            [
                (
                    "lost_found_reports",
                    str(_source_value(data, "sourceReportId", "source_report_id")),
                    target.source_report_id,
                ),
                (
                    "lost_found_reports",
                    str(
                        _source_value(data, "candidateReportId", "candidate_report_id")
                    ),
                    target.candidate_report_id,
                ),
            ]
        )
    elif entity in {"announcements", "events"}:
        refs.extend(
            [
                (
                    "campuses",
                    str(_source_value(data, "campusId", "campus_id")),
                    target.campus_id,
                ),
                (
                    "users",
                    str(
                        _source_value(
                            data,
                            "createdBy",
                            "createdByUid",
                            "createdByUserId",
                            "created_by_user_id",
                        )
                    ),
                    target.created_by_user_id,
                ),
            ]
        )
        if entity == "announcements":
            updated_by = _source_value(
                data, "updatedBy", "updatedByUid", "updated_by_user_id"
            )
            if updated_by:
                refs.append(("users", str(updated_by), target.updated_by_user_id))
    elif entity == "event_registrations":
        refs.extend(
            [
                ("events", str(data.get("__event_id")), target.event_id),
                ("users", str(data.get("__user_uid")), target.user_id),
            ]
        )
    elif entity == "notifications":
        refs.append(
            (
                "users",
                str(
                    _source_value(
                        data, "userUid", "userId", "user_id", default=record.document_id
                    )
                ),
                target.user_id,
            )
        )
    elif entity == "notification_preferences":
        refs.append(
            (
                "users",
                str(
                    _source_value(
                        data, "userId", "userUid", "user_id", default=record.document_id
                    )
                ),
                target.user_id,
            )
        )
    elif entity == "user_devices":
        refs.append(
            (
                "users",
                str(_source_value(data, "userId", "userUid", "user_id")),
                target.user_id,
            )
        )
    elif entity == "notification_outbox":
        refs.append(
            (
                "notifications",
                str(
                    _source_value(
                        data,
                        "notificationId",
                        "notification_id",
                        default=record.document_id,
                    )
                ),
                target.notification_id,
            )
        )
    elif entity == "notification_deliveries":
        refs.append(
            (
                "notification_outbox",
                str(_source_value(data, "notificationId", "notification_id")),
                target.outbox_id,
            )
        )
        refs.append(
            (
                "user_devices",
                str(_source_value(data, "deviceId", "device_id")),
                target.device_id,
            )
        )
    elif entity in AUDIT_LOG_ENTITIES:
        try:
            related_entity, source_entity_id, _ = _audit_entity_reference(entity, data)
        except MigrationRecordError:
            mismatches.append("audit_entity_reference")
        else:
            related = mappings.get(related_entity, {}).get(source_entity_id)
            if related is None or target.entity_id != str(related.id):
                mismatches.append(f"{related_entity}_reference")

        actor_uid = _source_value(data, "actorUid", "actor_uid", "uploaderUid")
        if actor_uid:
            actor = mappings.get("users", {}).get(str(actor_uid))
            if actor is None or target.actor_user_id != actor.id:
                mismatches.append("audit_actor_reference")
        elif target.actor_user_id is not None:
            mismatches.append("audit_actor_reference")

        campus_id = _source_value(data, "campusId", "campus_id")
        if campus_id:
            campus = mappings.get("campuses", {}).get(str(campus_id))
            if campus is None or target.campus_id != campus.id:
                mismatches.append("audit_campus_reference")

        if entity == "campus_assignment_audit":
            for name in ("previousCampusId", "newCampusId"):
                source_id = _source_value(data, name)
                if source_id and str(source_id) not in mappings.get("campuses", {}):
                    mismatches.append(f"{name[0].lower()}{name[1:]}_reference")
        elif entity == "lost_found_audit_logs":
            for name, parent_entity in (
                ("reportId", "lost_found_reports"),
                ("claimId", "lost_found_claims"),
            ):
                source_id = _source_value(data, name)
                if source_id and str(source_id) not in mappings.get(parent_entity, {}):
                    mismatches.append(f"{name[0].lower()}{name[1:]}_reference")
    for parent_entity, source_id, target_id in refs:
        parent = mappings.get(parent_entity, {}).get(source_id)
        if parent is None or parent.id != target_id:
            mismatches.append(f"{parent_entity}_reference")
    if entity == "queue_counters":
        source_active = _source_value(data, "activeCount", "active_count")
        if source_active is not None:
            try:
                expected_active = _integer(source_active, "active_count", minimum=0)
            except MigrationRecordError:
                mismatches.append("source_active_count")
            else:
                if expected_active != target.waiting_count + target.serving_count:
                    mismatches.append("active_count_reconciled_from_entries")
    if entity == "events":
        source_count = _source_value(data, "registeredCount", "registered_count")
        if source_count is not None:
            try:
                expected_count = _integer(source_count, "registered_count", minimum=0)
            except MigrationRecordError:
                mismatches.append("source_registered_count")
            else:
                if expected_count != target.registered_count:
                    mismatches.append("registered_count_reconciled_from_registrations")
    return mismatches


async def _reconcile_derived_collections(
    session: AsyncSession,
    db: Any,
    target_maps: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Perform the reconcile derived collections operation."""
    reports: dict[str, dict[str, Any]] = {}

    campus_code_records = _simple_records(db, "campus_codes")
    campuses = list(await session.scalars(select(Campus)))
    campus_by_code = {campus.code: campus for campus in campuses}
    campus_code_details: list[dict[str, Any]] = []
    campus_code_duplicates: list[dict[str, str]] = []
    campus_code_matched_ids: set[str] = set()
    campus_code_relationship_mismatches = 0
    campus_code_missing = 0
    campus_code_failed = 0
    source_codes: Counter[str] = Counter(
        record.document_id for record in campus_code_records
    )
    for code, count in source_codes.items():
        if count > 1:
            for record in [
                candidate
                for candidate in campus_code_records
                if candidate.document_id == code
            ][1:]:
                campus_code_duplicates.append(
                    {
                        "record_id_hash": _redacted_id(record.document_id),
                        "reason": "DUPLICATE_CAMPUS_CODE_DOCUMENT",
                    }
                )

    for record in campus_code_records:
        source_campus_id = _source_value(record.data, "campus_id", "campusId")
        target_campus = campus_by_code.get(record.document_id)
        expected_campus = (
            target_maps.get("campuses", {}).get(str(source_campus_id))
            if source_campus_id
            else None
        )
        mismatch_fields: list[str] = []
        if record.error_code:
            campus_code_failed += 1
            campus_code_missing += 1
            mismatch_fields.append("duplicate_source_document")
        if target_campus is None:
            campus_code_missing += int(not record.error_code)
            mismatch_fields.append("campus_code_target")
        elif expected_campus is None or expected_campus.id != target_campus.id:
            campus_code_relationship_mismatches += 1
            mismatch_fields.append("campus_reference")
        else:
            campus_code_matched_ids.add(str(target_campus.id))
        if mismatch_fields:
            campus_code_details.append(
                {
                    "record_id_hash": _redacted_id(record.document_id),
                    "relationship_fields": sorted(set(mismatch_fields)),
                }
            )

    campus_code_unexpected = (
        set(map(str, (campus.id for campus in campuses))) - campus_code_matched_ids
    )
    reports["campus_codes"] = {
        "source_count": len(campus_code_records),
        "target_count": len(campuses),
        "successfully_matched_records": len(campus_code_matched_ids),
        "missing_target_records": campus_code_missing,
        "unexpected_target_records": len(campus_code_unexpected),
        "duplicate_records": len(campus_code_duplicates),
        "relationship_reference_mismatches": campus_code_relationship_mismatches,
        "timestamp_read_state_mismatches": 0,
        "record_data_mismatches": 0,
        "could_not_be_migrated": campus_code_failed,
        "details": {
            "duplicates": campus_code_duplicates[:100],
            "mismatches": campus_code_details[:100],
            "unexpected_target_id_hashes": [
                _redacted_id(value) for value in sorted(campus_code_unexpected)[:100]
            ],
        },
    }

    active_records = _simple_records(db, "queue_active_entries")
    source_entries = {
        record.document_id: record for record in _simple_records(db, "queue_entries")
    }
    active_targets = list(
        await session.scalars(
            select(QueueEntry).where(
                QueueEntry.status.in_(
                    [QueueEntryStatus.WAITING, QueueEntryStatus.SERVING]
                )
            )
        )
    )
    queue_details: list[dict[str, Any]] = []
    queue_duplicates: list[dict[str, str]] = []
    active_source_target_ids: set[str] = set()
    queue_reference_mismatches = 0
    queue_missing = 0
    queue_failed = 0
    queue_matched = 0
    seen_active_keys: set[str] = set()
    for record in active_records:
        data = record.data
        queue_id = _source_value(data, "queueId", "queue_id")
        student_uid = _source_value(data, "studentUid", "student_uid")
        entry_id = _source_value(data, "entryId", "entry_id")
        status = str(_source_value(data, "status", default="")).upper()
        mismatch_fields: list[str] = []
        if (
            not queue_id
            or not student_uid
            or not entry_id
            or status
            not in {
                item.value
                for item in (
                    QueueEntryStatus.WAITING,
                    QueueEntryStatus.SERVING,
                    QueueEntryStatus.COMPLETED,
                    QueueEntryStatus.CANCELLED,
                )
            }
        ):
            queue_failed += 1
            mismatch_fields.append("malformed_active_entry")
        if queue_id and student_uid:
            expected_document_id = hashlib.sha256(
                f"{queue_id}:{student_uid}".encode("utf-8")
            ).hexdigest()
            if record.document_id != expected_document_id:
                mismatch_fields.append("active_entry_document_key")
        if record.document_id in seen_active_keys:
            queue_duplicates.append(
                {
                    "record_id_hash": _redacted_id(record.document_id),
                    "reason": "DUPLICATE_ACTIVE_ENTRY_DOCUMENT",
                }
            )
        seen_active_keys.add(record.document_id)

        source_entry = source_entries.get(str(entry_id)) if entry_id else None
        target_entry = (
            target_maps.get("queue_entries", {}).get(str(entry_id))
            if entry_id
            else None
        )
        if source_entry is None or target_entry is None:
            if status in {
                QueueEntryStatus.WAITING.value,
                QueueEntryStatus.SERVING.value,
            }:
                queue_missing += 1
            mismatch_fields.append("queue_entry_reference")
        else:
            if (
                _source_value(source_entry.data, "queueId", "queue_id") != queue_id
                or _source_value(
                    source_entry.data, "studentUid", "userUid", "userId", "user_id"
                )
                != student_uid
                or str(_source_value(source_entry.data, "status", default="")).upper()
                != status
                or getattr(target_entry.status, "value", target_entry.status) != status
            ):
                mismatch_fields.append("queue_entry_state_reference")
            if status in {
                QueueEntryStatus.WAITING.value,
                QueueEntryStatus.SERVING.value,
            }:
                active_source_target_ids.add(str(target_entry.id))
                queue_matched += int(not mismatch_fields)
        if mismatch_fields:
            queue_reference_mismatches += int(
                any(field != "malformed_active_entry" for field in mismatch_fields)
            )
            queue_details.append(
                {
                    "record_id_hash": _redacted_id(record.document_id),
                    "relationship_fields": sorted(set(mismatch_fields)),
                }
            )

    target_active_ids = {str(entry.id) for entry in active_targets}
    unexpected_active_ids = target_active_ids - active_source_target_ids
    reports["queue_active_entries"] = {
        "source_count": len(active_records),
        "target_count": len(active_targets),
        "active_source_count": sum(
            str(_source_value(record.data, "status", default="")).upper()
            in {QueueEntryStatus.WAITING.value, QueueEntryStatus.SERVING.value}
            for record in active_records
        ),
        "successfully_matched_records": queue_matched,
        "missing_target_records": queue_missing,
        "unexpected_target_records": len(unexpected_active_ids),
        "duplicate_records": len(queue_duplicates),
        "relationship_reference_mismatches": queue_reference_mismatches,
        "timestamp_read_state_mismatches": 0,
        "record_data_mismatches": 0,
        "could_not_be_migrated": queue_failed,
        "details": {
            "duplicates": queue_duplicates[:100],
            "mismatches": queue_details[:100],
            "unexpected_target_id_hashes": [
                _redacted_id(value) for value in sorted(unexpected_active_ids)[:100]
            ],
        },
    }
    return reports


async def reconcile_firestore(session: AsyncSession, db: Any) -> dict[str, Any]:
    """Compare current source records with their PostgreSQL migration mappings."""
    records_by_entity = source_records(db)
    all_ledgers = list(await session.scalars(select(FirestoreMigrationDocument)))
    ledger_by_key = {
        (entry.source_collection, entry.source_document_id): entry
        for entry in all_ledgers
    }
    target_maps: dict[str, dict[str, Any]] = {}
    for entity, records in records_by_entity.items():
        mapped: dict[str, Any] = {}
        for record in records:
            ledger = ledger_by_key.get((record.source_collection, record.document_id))
            if ledger is None or ledger.status != "MIGRATED":
                continue
            target = await _target_for_entry(session, ledger, ENTITY_MODELS[entity])
            if target is not None:
                mapped[record.document_id] = target
        target_maps[entity] = mapped

    report: dict[str, Any] = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "target_scope_note": (
            "Target counts include all PostgreSQL rows. Unmapped rows are reported as unexpected; "
            "use an empty disposable target to interpret that count as migration-created drift."
        ),
        "entities": {},
        "derived_collections": {},
    }
    for entity, records in records_by_entity.items():
        model = ENTITY_MODELS[entity]
        target_query = select(model)
        if entity in AUDIT_LOG_ENTITIES:
            target_query = target_query.where(AuditLog.source_collection == entity)
        rows = list(await session.scalars(target_query))
        primary_key_name = model.__mapper__.primary_key[0].key
        target_by_id = {str(getattr(row, primary_key_name)): row for row in rows}
        current_target_ids: set[str] = set()
        matched = 0
        missing_target = 0
        could_not_migrate = 0
        relationship_mismatch_count = 0
        timestamp_mismatch_count = 0
        data_mismatch_count = 0
        duplicate_details: list[dict[str, str]] = []
        mismatch_details: list[dict[str, Any]] = []
        source_key_buckets: dict[tuple[str, str], list[SourceRecord]] = defaultdict(
            list
        )
        for record in records:
            for key in _duplicate_source_keys(entity, record):
                source_key_buckets[key].append(record)
            if record.error_code:
                duplicate_details.append(
                    {
                        "record_id_hash": _redacted_id(record.document_id),
                        "reason": record.error_code,
                    }
                )

        for (kind, _), duplicates in source_key_buckets.items():
            if len(duplicates) < 2:
                continue
            for duplicate in sorted(
                duplicates, key=lambda item: (item.source_collection, item.document_id)
            )[1:]:
                duplicate_details.append(
                    {
                        "record_id_hash": _redacted_id(duplicate.document_id),
                        "reason": f"DUPLICATE_{kind.upper()}",
                    }
                )

        for record in records:
            entry = ledger_by_key.get((record.source_collection, record.document_id))
            target = None
            if entry is not None and entry.status == "MIGRATED":
                target = await _target_for_entry(session, entry, model)
            if target is not None:
                target_id = str(getattr(target, primary_key_name))
                current_target_ids.add(target_id)
            if entry is None or entry.status != "MIGRATED" or target is None:
                missing_target += 1
                could_not_migrate += 1
                mismatch_details.append(
                    {
                        "record_id_hash": _redacted_id(record.document_id),
                        "reason": entry.error_message
                        if entry and entry.error_message
                        else "MISSING_MIGRATED_TARGET",
                    }
                )
                continue

            source_changed = entry.checksum != _source_checksum(record)
            target_changed = (
                entry.target_checksum is None
                or entry.target_checksum != _target_checksum(target)
            )
            relations = _relationship_mismatches(entity, record, target, target_maps)
            timestamps = _timestamp_mismatches(entity, record, target)
            if relations:
                relationship_mismatch_count += 1
            if timestamps:
                timestamp_mismatch_count += 1
            if source_changed or target_changed:
                data_mismatch_count += 1
            if (
                source_changed
                or target_changed
                or relations
                or timestamps
                or record.error_code
            ):
                mismatch_details.append(
                    {
                        "record_id_hash": _redacted_id(record.document_id),
                        "reason": "RECONCILIATION_MISMATCH",
                        "source_changed": source_changed,
                        "target_changed": target_changed,
                        "relationship_fields": sorted(set(relations)),
                        "timestamp_or_read_state_fields": sorted(set(timestamps)),
                    }
                )
            else:
                matched += 1

        derived_target_ids = {
            entry.target_id
            for entry in all_ledgers
            if entry.target_table == model.__tablename__
            and entry.status == "DERIVED"
            and entry.target_id
        }
        unexpected_ids = set(target_by_id) - current_target_ids - derived_target_ids
        duplicate_target_keys: Counter[tuple[Any, ...]] = Counter()
        for row in rows:
            key: tuple[Any, ...] | None = None
            if entity == "campuses":
                key = (row.code,)
            elif entity == "users":
                key = (row.email.lower(),)
            elif entity == "queue_entries":
                key = (row.queue_id, row.token_number)
            elif entity == "lost_found_matches":
                key = (row.source_report_id, row.candidate_report_id)
            elif entity == "user_devices":
                key = (row.token_hash,)
            elif entity == "notification_preferences":
                key = (row.user_id,)
            if key is not None:
                duplicate_target_keys[key] += 1
        target_duplicate_count = sum(
            count - 1 for count in duplicate_target_keys.values() if count > 1
        )

        report["entities"][entity] = {
            "source_count": len(records),
            "target_count": len(rows),
            "successfully_matched_records": matched,
            "missing_target_records": missing_target,
            "unexpected_target_records": len(unexpected_ids),
            "duplicate_records": len(duplicate_details) + target_duplicate_count,
            "relationship_reference_mismatches": relationship_mismatch_count,
            "timestamp_read_state_mismatches": timestamp_mismatch_count,
            "record_data_mismatches": data_mismatch_count,
            "could_not_be_migrated": could_not_migrate,
            "derived_target_records": len(derived_target_ids),
            "details": {
                "duplicates": duplicate_details[:100],
                "mismatches": mismatch_details[:100],
                "unexpected_target_id_hashes": [
                    _redacted_id(value) for value in sorted(unexpected_ids)[:100]
                ],
            },
        }
    report["derived_collections"] = await _reconcile_derived_collections(
        session,
        db,
        target_maps,
    )
    return report
