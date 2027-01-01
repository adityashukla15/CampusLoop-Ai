"""PostgreSQL-backed application feature routes."""

from datetime import date, datetime, timezone
import base64
import binascii
from hashlib import sha256
import logging
import re
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    UploadFile,
    File,
    status,
)
from pydantic import (
    AliasChoices,
    BaseModel,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps_auth_v2 import get_auth_v2_user, require_auth_v2_roles
from app.database.session import get_db
from app.core.config import settings
from app.core.rate_limit import (
    QUEUE_WRITE_POLICY,
    WRITE_POLICY,
    rate_limit_dependency,
)
from app.core.device_tokens import DeviceTokenEncryptionError, encrypt_device_token
from app.modules.notifications.providers import (
    configured_notification_providers,
    notification_provider_status,
    web_push_registration_enabled,
)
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
from app.models.identity import User, UserRole
from app.models.audit import AuditLog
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
from app.models.notifications import (
    DevicePlatform,
    DeviceProvider,
    Notification,
    NotificationOutbox,
    NotificationPreferences,
    NotificationType,
    UserDevice,
)
from app.models.queues import Queue, QueueCounter, QueueEntry, QueueEntryStatus
from app.modules.queues.reconciliation_schemas import (
    QueueCounterReconciliationRequest,
    QueueCounterReconciliationResponse,
)
from app.modules.lost_found.matching_service import find_matches
from app.modules.queues.prediction_service import predict_postgres_queue_wait
from app.modules.queues.prediction import predict_wait_time
from app.workers.notification_outbox_worker import (
    process_postgres_notification_outbox,
)
from app.modules.lost_found.image_service import (
    ImageKitConfigurationError,
    ImageKitDeleteError,
    ImageKitSigningError,
    ImageKitUploadError,
    build_signed_url,
    get_imagekit_client,
)


router = APIRouter(prefix="/auth-v2", tags=["PostgreSQL Application Features"])
logger = logging.getLogger(__name__)
write_rate_limit = rate_limit_dependency(WRITE_POLICY)
queue_write_rate_limit = rate_limit_dependency(QUEUE_WRITE_POLICY)
MAX_QUEUE_RECONCILIATION_ENTRIES = 5000


def error(status_code: int, code: str, message: str) -> HTTPException:
    """Perform the error operation."""
    return HTTPException(
        status_code=status_code, detail={"code": code, "message": message}
    )


async def parse_payload(request: Request, schema):
    """Parse payload."""
    try:
        return schema.model_validate(await request.json())
    except ValidationError:
        raise error(
            422,
            "VALIDATION_ERROR",
            "Request data is invalid.",
        ) from None


def ensure_campus(user: User) -> UUID:
    """Ensure campus."""
    if user.campus_id is None:
        raise error(
            403, "CAMPUS_NOT_ASSIGNED", "Your account is not assigned to a campus."
        )
    return user.campus_id


def ensure_resource_campus(user: User, campus_id: UUID) -> None:
    """Ensure resource campus."""
    if user.role != UserRole.ADMIN and user.campus_id != campus_id:
        raise error(404, "RESOURCE_NOT_FOUND", "Resource does not exist.")


async def persist_notification_batch_safely(
    db: AsyncSession,
    notifications: list[Notification],
) -> None:
    """Perform the persist notification batch safely operation."""
    if not notifications:
        return
    db.add_all(notifications)
    try:
        await db.flush()
        db.add_all(
            [
                NotificationOutbox(
                    notification_id=notification.id,
                    status="PENDING",
                    next_attempt_at=datetime.now(timezone.utc),
                    max_attempts=settings.NOTIFICATION_OUTBOX_MAX_ATTEMPTS,
                )
                for notification in notifications
            ]
        )
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.warning(
            "PostgreSQL application notifications could not be persisted error_type=%s",
            type(exc).__name__,
        )


async def persist_notification_safely(
    db: AsyncSession,
    *,
    user_id: UUID,
    notification_type: NotificationType,
    title: str,
    body: str,
    event_key: str,
    data: dict,
) -> None:
    """Perform the persist notification safely operation."""
    await persist_notification_batch_safely(
        db,
        [
            Notification(
                user_id=user_id,
                type=notification_type,
                title=title,
                body=body,
                event_key=event_key,
                data=data,
            )
        ],
    )


async def notify_event_registrants_safely(
    db: AsyncSession,
    event: Event,
) -> None:
    """Perform the notify event registrants safely operation."""
    last_registration_id: UUID | None = None
    while True:
        statement = (
            select(EventRegistration.id, EventRegistration.user_id)
            .where(
                EventRegistration.event_id == event.id,
                EventRegistration.cancelled_at.is_(None),
            )
            .order_by(EventRegistration.id.asc())
            .limit(500)
        )
        if last_registration_id is not None:
            statement = statement.where(EventRegistration.id > last_registration_id)
        rows = (await db.execute(statement)).all()
        if not rows:
            return

        await persist_notification_batch_safely(
            db,
            [
                Notification(
                    user_id=user_id,
                    type=NotificationType.SYSTEM,
                    title="Event cancelled",
                    body=f"{event.title} has been cancelled.",
                    event_key=f"event-cancelled:{event.id}:{user_id}",
                    data={
                        "event_id": str(event.id),
                        "action": "EVENT_CANCELLED",
                    },
                )
                for _, user_id in rows
            ],
        )
        last_registration_id = rows[-1].id


class QueueCreate(BaseModel):
    """Represent QueueCreate data and behavior."""

    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    estimated_service_minutes: int = Field(default=5, ge=1, le=120)
    max_capacity: int | None = Field(default=None, ge=1, le=500)


class QueueUpdate(BaseModel):
    """Represent QueueUpdate data and behavior."""

    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    estimated_service_minutes: int | None = Field(default=None, ge=1, le=120)
    max_capacity: int | None = Field(default=None, ge=1, le=500)
    is_active: bool | None = None
    is_paused: bool | None = None


def queue_dict(queue: Queue) -> dict:
    """Perform the queue dict operation."""
    return {
        "id": str(queue.id),
        "campus_id": str(queue.campus_id),
        "name": queue.name,
        "description": queue.description,
        "estimated_service_minutes": queue.estimated_service_minutes,
        "max_capacity": queue.max_capacity,
        "is_active": queue.is_active,
        "is_paused": queue.is_paused,
        "created_at": queue.created_at,
        "updated_at": queue.updated_at,
    }


@router.get("/queues")
async def list_queues(
    active_only: bool = True,
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List queues."""
    statement = select(Queue)
    if user.role != UserRole.ADMIN:
        campus_id = ensure_campus(user)
        statement = statement.where(Queue.campus_id == campus_id)
    if active_only:
        statement = statement.where(Queue.is_active == True)
    statement = statement.order_by(Queue.created_at.desc()).limit(limit)
    result = await db.execute(statement)
    return [queue_dict(item) for item in result.scalars().all()]


@router.post("/queues", status_code=201, dependencies=[Depends(write_rate_limit)])
async def create_queue(
    request: Request,
    campus_id: UUID | None = None,
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF)),
    db: AsyncSession = Depends(get_db),
):
    """Create queue."""
    payload = await parse_payload(request, QueueCreate)
    target_campus_id = (
        campus_id
        if user.role == UserRole.ADMIN and campus_id is not None
        else ensure_campus(user)
    )
    queue = Queue(campus_id=target_campus_id, **payload.model_dump())
    db.add(queue)
    await db.flush()
    db.add(QueueCounter(queue_id=queue.id))
    await db.commit()
    await db.refresh(queue)
    return queue_dict(queue)


@router.get("/queues/my-entries")
async def my_entries(
    user: User = Depends(require_auth_v2_roles(UserRole.STUDENT)),
    db: AsyncSession = Depends(get_db),
):
    """Perform the my entries operation."""
    result = await db.execute(
        select(QueueEntry)
        .where(
            QueueEntry.user_id == user.id,
            QueueEntry.status.in_([QueueEntryStatus.WAITING, QueueEntryStatus.SERVING]),
        )
        .order_by(QueueEntry.joined_at.desc())
    )
    return [queue_entry_dict(item) for item in result.scalars().all()]


@router.get("/queues/{queue_id}")
async def get_queue(
    queue_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Return queue."""
    queue = await db.get(Queue, queue_id)
    if queue is None:
        raise error(404, "QUEUE_NOT_FOUND", "Queue does not exist.")
    ensure_resource_campus(user, queue.campus_id)
    return queue_dict(queue)


@router.get("/queues/{queue_id}/status")
async def queue_status(
    queue_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the queue status operation."""
    queue = await db.get(Queue, queue_id)
    if queue is None:
        raise error(404, "QUEUE_NOT_FOUND", "Queue does not exist.")
    ensure_resource_campus(user, queue.campus_id)
    counter = await db.get(QueueCounter, queue_id)
    entries_result = await db.execute(
        select(QueueEntry)
        .where(
            QueueEntry.queue_id == queue_id,
            QueueEntry.status.in_([QueueEntryStatus.WAITING, QueueEntryStatus.SERVING]),
        )
        .order_by(QueueEntry.token_number.asc())
    )
    entries = entries_result.scalars().all()
    queue_load = (counter.waiting_count if counter else 0) + (
        counter.serving_count if counter else 0
    )
    ml_wait, prediction_source = predict_postgres_queue_wait(
        queue_id=str(queue_id),
        queue_load=queue_load,
        estimated_service_minutes=queue.estimated_service_minutes,
    )
    predicted_wait = (
        ml_wait
        if ml_wait is not None
        else predict_wait_time(
            waiting_count=counter.waiting_count if counter else 0,
            serving_count=counter.serving_count if counter else 0,
            estimated_service_minutes=queue.estimated_service_minutes,
        )
    )
    for waiting_entry in entries:
        if waiting_entry.status == QueueEntryStatus.WAITING:
            waiting_entry.estimated_wait_minutes = predicted_wait
            waiting_entry.prediction_source = prediction_source
    await db.commit()
    my_entry = next((entry for entry in entries if entry.user_id == user.id), None)
    position = None
    if my_entry:
        waiting_before = sum(
            1
            for entry in entries
            if entry.status == QueueEntryStatus.WAITING
            and entry.token_number < my_entry.token_number
        )
        position = waiting_before + 1
    return {
        "queue": queue_dict(queue),
        "waiting_count": counter.waiting_count if counter else 0,
        "serving_count": counter.serving_count if counter else 0,
        "current_token": entries[0].token_number if entries else None,
        "my_position": position,
        "my_token": my_entry.token_number if my_entry else None,
        "estimated_wait_minutes": my_entry.estimated_wait_minutes if my_entry else 0,
    }


@router.patch("/queues/{queue_id}", dependencies=[Depends(write_rate_limit)])
async def update_queue(
    queue_id: UUID,
    request: Request,
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF)),
    db: AsyncSession = Depends(get_db),
):
    """Update queue."""
    payload = await parse_payload(request, QueueUpdate)
    queue = await db.get(Queue, queue_id)
    if queue is None:
        raise error(404, "QUEUE_NOT_FOUND", "Queue does not exist.")
    ensure_resource_campus(user, queue.campus_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(queue, field, value)
    await db.commit()
    await db.refresh(queue)
    return queue_dict(queue)


@router.post(
    "/queues/{queue_id}/entries",
    status_code=201,
    dependencies=[Depends(queue_write_rate_limit)],
)
async def join_queue(
    queue_id: UUID,
    user: User = Depends(require_auth_v2_roles(UserRole.STUDENT)),
    db: AsyncSession = Depends(get_db),
):
    """Perform the join queue operation."""
    queue = await db.execute(
        select(Queue).where(Queue.id == queue_id).with_for_update()
    )
    queue_row = queue.scalar_one_or_none()
    if queue_row is None:
        raise error(404, "QUEUE_NOT_FOUND", "Queue does not exist.")
    ensure_resource_campus(user, queue_row.campus_id)
    if not queue_row.is_active:
        raise error(409, "QUEUE_INACTIVE", "Queue is inactive.")
    if queue_row.is_paused:
        raise error(409, "QUEUE_PAUSED", "Queue is paused.")

    duplicate = await db.execute(
        select(QueueEntry).where(
            QueueEntry.queue_id == queue_id,
            QueueEntry.user_id == user.id,
            QueueEntry.status.in_([QueueEntryStatus.WAITING, QueueEntryStatus.SERVING]),
        )
    )
    if duplicate.scalar_one_or_none() is not None:
        raise error(
            409, "DUPLICATE_ACTIVE_ENTRY", "You already have an active queue entry."
        )

    counter = await db.execute(
        select(QueueCounter).where(QueueCounter.queue_id == queue_id).with_for_update()
    )
    counter_row = counter.scalar_one_or_none()
    if counter_row is None:
        counter_row = QueueCounter(queue_id=queue_id)
        db.add(counter_row)
        await db.flush()
    if (
        queue_row.max_capacity is not None
        and counter_row.waiting_count + counter_row.serving_count
        >= queue_row.max_capacity
    ):
        raise error(409, "QUEUE_CAPACITY_REACHED", "Queue capacity has been reached.")

    token = counter_row.next_token
    counter_row.next_token += 1
    counter_row.waiting_count += 1
    counter_row.version += 1
    now = datetime.now(timezone.utc)
    queue_load = counter_row.waiting_count + counter_row.serving_count
    ml_wait, prediction_source = predict_postgres_queue_wait(
        queue_id=str(queue_id),
        queue_load=queue_load,
        estimated_service_minutes=queue_row.estimated_service_minutes,
    )
    estimated_wait = (
        ml_wait
        if ml_wait is not None
        else predict_wait_time(
            waiting_count=counter_row.waiting_count,
            serving_count=counter_row.serving_count,
            estimated_service_minutes=queue_row.estimated_service_minutes,
        )
    )
    entry = QueueEntry(
        queue_id=queue_id,
        user_id=user.id,
        token_number=token,
        status=QueueEntryStatus.WAITING,
        estimated_wait_minutes=estimated_wait,
        prediction_source=prediction_source,
        joined_at=now,
        queue_load_at_join=queue_load,
        estimated_service_minutes_at_join=queue_row.estimated_service_minutes,
        joined_hour_utc=now.hour,
        joined_day_of_week_utc=now.weekday(),
    )
    db.add(entry)
    await db.commit()
    await persist_notification_safely(
        db,
        user_id=user.id,
        notification_type=NotificationType.QUEUE_JOINED,
        title="Queue joined",
        body=f"You joined {queue_row.name} with token {token}.",
        event_key=f"queue-entry:{entry.id}:queue_joined",
        data={
            "entry_id": str(entry.id),
            "queue_id": str(queue_id),
            "token_number": token,
        },
    )
    await db.refresh(entry)
    return queue_entry_dict(entry)


def queue_entry_dict(entry: QueueEntry) -> dict:
    """Perform the queue entry dict operation."""
    return {
        "id": str(entry.id),
        "queue_id": str(entry.queue_id),
        "user_id": str(entry.user_id),
        "token_number": entry.token_number,
        "status": entry.status.value,
        "estimated_wait_minutes": entry.estimated_wait_minutes,
        "prediction_source": entry.prediction_source,
        "joined_at": entry.joined_at,
        "started_at": entry.started_at,
        "completed_at": entry.completed_at,
        "queue_load_at_join": entry.queue_load_at_join,
        "estimated_service_minutes_at_join": entry.estimated_service_minutes_at_join,
        "joined_hour_utc": entry.joined_hour_utc,
        "joined_day_of_week_utc": entry.joined_day_of_week_utc,
        "actual_wait_seconds": entry.actual_wait_seconds,
    }


@router.patch(
    "/queues/entries/{entry_id}/cancel", dependencies=[Depends(queue_write_rate_limit)]
)
async def cancel_entry(
    entry_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the cancel entry operation."""
    result = await db.execute(
        select(QueueEntry).where(QueueEntry.id == entry_id).with_for_update()
    )
    entry = result.scalar_one_or_none()
    if entry is None or (
        entry.user_id != user.id and user.role not in (UserRole.ADMIN, UserRole.STAFF)
    ):
        raise error(404, "QUEUE_ENTRY_NOT_FOUND", "Queue entry does not exist.")
    queue = await db.get(Queue, entry.queue_id)
    ensure_resource_campus(user, queue.campus_id)
    if entry.status not in (QueueEntryStatus.WAITING, QueueEntryStatus.SERVING):
        raise error(409, "QUEUE_ENTRY_STATE", "Queue entry cannot be cancelled.")
    counter = await db.execute(
        select(QueueCounter)
        .where(QueueCounter.queue_id == entry.queue_id)
        .with_for_update()
    )
    counter_row = counter.scalar_one()
    if entry.status == QueueEntryStatus.WAITING:
        counter_row.waiting_count = max(0, counter_row.waiting_count - 1)
    else:
        counter_row.serving_count = max(0, counter_row.serving_count - 1)
    counter_row.version += 1
    entry.status = QueueEntryStatus.CANCELLED
    entry.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await persist_notification_safely(
        db,
        user_id=entry.user_id,
        notification_type=NotificationType.QUEUE_CANCELLED,
        title="Queue entry cancelled",
        body=f"Your entry in {queue.name} was cancelled.",
        event_key=f"queue-entry:{entry.id}:queue_cancelled",
        data={
            "entry_id": str(entry.id),
            "queue_id": str(entry.queue_id),
            "token_number": entry.token_number,
        },
    )
    await db.refresh(entry)
    return queue_entry_dict(entry)


@router.patch(
    "/queues/entries/{entry_id}/serve", dependencies=[Depends(queue_write_rate_limit)]
)
async def serve_entry(
    entry_id: UUID,
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF)),
    db: AsyncSession = Depends(get_db),
):
    """Perform the serve entry operation."""
    result = await db.execute(
        select(QueueEntry).where(QueueEntry.id == entry_id).with_for_update()
    )
    entry = result.scalar_one_or_none()
    if entry is None:
        raise error(404, "QUEUE_ENTRY_NOT_FOUND", "Queue entry does not exist.")
    queue = await db.get(Queue, entry.queue_id)
    ensure_resource_campus(user, queue.campus_id)
    if entry.status != QueueEntryStatus.WAITING:
        raise error(409, "QUEUE_ENTRY_STATE", "Queue entry is not waiting.")
    counter = await db.execute(
        select(QueueCounter)
        .where(QueueCounter.queue_id == entry.queue_id)
        .with_for_update()
    )
    counter_row = counter.scalar_one()
    counter_row.waiting_count = max(0, counter_row.waiting_count - 1)
    counter_row.serving_count += 1
    counter_row.version += 1
    entry.status = QueueEntryStatus.SERVING
    entry.started_at = datetime.now(timezone.utc)
    await db.commit()
    await persist_notification_safely(
        db,
        user_id=entry.user_id,
        notification_type=NotificationType.QUEUE_SERVING,
        title="Your turn is being served",
        body=f"Token {entry.token_number} at {queue.name} is now being served.",
        event_key=f"queue-entry:{entry.id}:queue_serving",
        data={
            "entry_id": str(entry.id),
            "queue_id": str(entry.queue_id),
            "token_number": entry.token_number,
        },
    )
    await db.refresh(entry)
    return queue_entry_dict(entry)


@router.patch(
    "/queues/entries/{entry_id}/complete",
    dependencies=[Depends(queue_write_rate_limit)],
)
async def complete_entry(
    entry_id: UUID,
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF)),
    db: AsyncSession = Depends(get_db),
):
    """Perform the complete entry operation."""
    result = await db.execute(
        select(QueueEntry).where(QueueEntry.id == entry_id).with_for_update()
    )
    entry = result.scalar_one_or_none()
    if entry is None:
        raise error(404, "QUEUE_ENTRY_NOT_FOUND", "Queue entry does not exist.")
    queue = await db.get(Queue, entry.queue_id)
    ensure_resource_campus(user, queue.campus_id)
    if entry.status != QueueEntryStatus.SERVING:
        raise error(409, "QUEUE_ENTRY_STATE", "Queue entry is not being served.")
    counter = await db.execute(
        select(QueueCounter)
        .where(QueueCounter.queue_id == entry.queue_id)
        .with_for_update()
    )
    counter_row = counter.scalar_one()
    counter_row.serving_count = max(0, counter_row.serving_count - 1)
    counter_row.version += 1
    now = datetime.now(timezone.utc)
    entry.status = QueueEntryStatus.COMPLETED
    entry.completed_at = now
    if entry.started_at:
        entry.service_duration_seconds = max(
            0, int((now - entry.started_at).total_seconds())
        )
        entry.actual_wait_seconds = max(
            0, int((entry.started_at - entry.joined_at).total_seconds())
        )
    await db.commit()
    await persist_notification_safely(
        db,
        user_id=entry.user_id,
        notification_type=NotificationType.QUEUE_COMPLETED,
        title="Queue service completed",
        body=f"Your service at {queue.name} is complete.",
        event_key=f"queue-entry:{entry.id}:queue_completed",
        data={
            "entry_id": str(entry.id),
            "queue_id": str(entry.queue_id),
            "token_number": entry.token_number,
        },
    )
    await db.refresh(entry)
    return queue_entry_dict(entry)


@router.post(
    "/queues/{queue_id}/reconcile",
    response_model=QueueCounterReconciliationResponse,
    dependencies=[Depends(write_rate_limit)],
)
async def reconcile_queue_counters(
    queue_id: UUID,
    request: Request,
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Perform the reconcile queue counters operation."""
    payload = await parse_payload(request, QueueCounterReconciliationRequest)
    queue = await db.execute(
        select(Queue).where(Queue.id == queue_id).with_for_update()
    )
    queue_row = queue.scalar_one_or_none()
    if queue_row is None:
        raise error(404, "QUEUE_NOT_FOUND", "Queue does not exist.")

    entry_result = await db.execute(
        select(QueueEntry)
        .where(QueueEntry.queue_id == queue_id)
        .order_by(QueueEntry.token_number.asc())
        .limit(MAX_QUEUE_RECONCILIATION_ENTRIES + 1)
        .with_for_update()
    )
    entries = entry_result.scalars().all()
    complete = len(entries) <= MAX_QUEUE_RECONCILIATION_ENTRIES
    inspected_entries = entries[:MAX_QUEUE_RECONCILIATION_ENTRIES]

    counter_result = await db.execute(
        select(QueueCounter).where(QueueCounter.queue_id == queue_id).with_for_update()
    )
    counter = counter_result.scalar_one_or_none()
    stored_active_count = (
        counter.waiting_count + counter.serving_count if counter else None
    )
    stored_last_token_number = counter.next_token - 1 if counter else None

    if complete:
        actual_waiting_count = sum(
            entry.status == QueueEntryStatus.WAITING for entry in inspected_entries
        )
        actual_serving_count = sum(
            entry.status == QueueEntryStatus.SERVING for entry in inspected_entries
        )
        actual_active_count = actual_waiting_count + actual_serving_count
        highest_token_number = max(
            (entry.token_number for entry in inspected_entries),
            default=0,
        )
        needs_repair = (
            stored_active_count != actual_active_count
            or stored_last_token_number is None
            or stored_last_token_number < highest_token_number
        )
    else:
        actual_waiting_count = None
        actual_serving_count = None
        actual_active_count = None
        highest_token_number = None
        needs_repair = None

    repaired = False
    if payload.apply and complete and needs_repair:
        if counter is None:
            counter = QueueCounter(
                queue_id=queue_id,
                next_token=1,
                waiting_count=0,
                serving_count=0,
                version=1,
            )
            db.add(counter)
        assert actual_waiting_count is not None
        assert actual_serving_count is not None
        assert highest_token_number is not None
        counter.waiting_count = actual_waiting_count
        counter.serving_count = actual_serving_count
        counter.next_token = max(counter.next_token, highest_token_number + 1)
        counter.version += 1
        db.add(
            AuditLog(
                actor_user_id=user.id,
                action="QUEUE_COUNTERS_RECONCILED",
                entity_type="queue",
                entity_id=str(queue_id),
                campus_id=queue_row.campus_id,
                details={
                    "stored_active_count": stored_active_count,
                    "actual_active_count": actual_active_count,
                    "stored_last_token_number": stored_last_token_number,
                    "highest_token_number": highest_token_number,
                    "scanned_entries": len(inspected_entries),
                },
            )
        )
        repaired = True
        await db.commit()
    elif payload.apply:
        await db.commit()

    return {
        "queue_id": str(queue_id),
        "stored_active_count": stored_active_count,
        "actual_active_count": actual_active_count,
        "stored_last_token_number": stored_last_token_number,
        "highest_token_number": highest_token_number,
        "scanned_entries": len(inspected_entries),
        "scan_limit": MAX_QUEUE_RECONCILIATION_ENTRIES,
        "complete": complete,
        "needs_repair": needs_repair,
        "repaired": repaired,
    }


class LostFoundCreate(BaseModel):
    """Represent LostFoundCreate data and behavior."""

    report_type: ReportType
    item_title: str = Field(min_length=2, max_length=150)
    description: str = Field(min_length=10, max_length=5000)
    category: ReportCategory
    location: str = Field(min_length=2, max_length=300)
    lost_found_date: date
    item_characteristics: dict = Field(default_factory=dict)


class LostFoundUpdate(BaseModel):
    """Represent LostFoundUpdate data and behavior."""

    item_title: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, min_length=10, max_length=5000)
    location: str | None = Field(default=None, min_length=2, max_length=300)
    status: ReportStatus | None = None


class ClaimCreate(BaseModel):
    """Represent ClaimCreate data and behavior."""

    message: str = Field(min_length=10, max_length=3000)
    evidence: dict = Field(default_factory=dict)


class ClaimReview(BaseModel):
    """Represent ClaimReview data and behavior."""

    decision: ClaimStatus
    review_note: str | None = Field(default=None, max_length=3000)

    @field_validator("decision")
    @classmethod
    def validate_decision(cls, value: ClaimStatus) -> ClaimStatus:
        """Validate decision."""
        if value not in (
            ClaimStatus.APPROVED,
            ClaimStatus.REJECTED,
            ClaimStatus.DISPUTED,
        ):
            raise ValueError("Review decision must be APPROVED, REJECTED, or DISPUTED.")
        return value


def report_dict(report: LostFoundReport) -> dict:
    """Perform the report dict operation."""
    return {
        "id": str(report.id),
        "campus_id": str(report.campus_id),
        "reporter_user_id": str(report.reporter_user_id),
        "reporter_uid": str(report.reporter_user_id),
        "report_type": report.report_type.value,
        "item_title": report.item_title,
        "description": report.description,
        "category": report.category.value,
        "location": report.location,
        "lost_found_date": report.lost_found_date,
        "item_characteristics": report.item_characteristics,
        "status": report.status.value,
        "created_at": report.created_at,
    }


@router.get("/lost-found/reports")
async def list_reports(
    report_type: ReportType | None = None,
    category: ReportCategory | None = None,
    status_filter: ReportStatus | None = Query(default=None, alias="status"),
    mine: bool = False,
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List reports."""
    statement = select(LostFoundReport)
    if user.role != UserRole.ADMIN:
        statement = statement.where(LostFoundReport.campus_id == ensure_campus(user))
    if mine:
        statement = statement.where(LostFoundReport.reporter_user_id == user.id)
    if report_type:
        statement = statement.where(LostFoundReport.report_type == report_type)
    if category:
        statement = statement.where(LostFoundReport.category == category)
    if status_filter:
        statement = statement.where(LostFoundReport.status == status_filter)
    statement = statement.order_by(LostFoundReport.created_at.desc()).limit(limit)
    result = await db.execute(statement)
    return [report_dict(item) for item in result.scalars().all()]


@router.post(
    "/lost-found/reports", status_code=201, dependencies=[Depends(write_rate_limit)]
)
async def create_report(
    request: Request,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Create report."""
    payload = await parse_payload(request, LostFoundCreate)
    report = LostFoundReport(
        campus_id=ensure_campus(user), reporter_user_id=user.id, **payload.model_dump()
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    return report_dict(report)


@router.post(
    "/lost-found/reports/{report_id}/claims",
    status_code=201,
    dependencies=[Depends(write_rate_limit)],
)
async def create_claim(
    report_id: UUID,
    request: Request,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Create claim."""
    payload = await parse_payload(request, ClaimCreate)
    report = await db.get(LostFoundReport, report_id)
    if report is None:
        raise error(404, "REPORT_NOT_FOUND", "Lost & Found report does not exist.")
    ensure_resource_campus(user, report.campus_id)
    if report.reporter_user_id == user.id:
        raise error(409, "SELF_CLAIM_NOT_ALLOWED", "You cannot claim your own report.")
    duplicate = await db.execute(
        select(LostFoundClaim).where(
            LostFoundClaim.report_id == report_id,
            LostFoundClaim.claimant_user_id == user.id,
            LostFoundClaim.status.in_(["PENDING", "DISPUTED"]),
        )
    )
    if duplicate.scalar_one_or_none() is not None:
        raise error(409, "DUPLICATE_CLAIM", "An active claim already exists.")
    claim = LostFoundClaim(
        report_id=report_id,
        claimant_user_id=user.id,
        campus_id=report.campus_id,
        message=payload.message,
        evidence=payload.evidence,
    )
    db.add(claim)
    await db.commit()
    await persist_notification_safely(
        db,
        user_id=report.reporter_user_id,
        notification_type=NotificationType.SYSTEM,
        title="New Lost & Found claim",
        body=f"A user submitted a claim for {report.item_title}.",
        event_key=f"lost-found-claim:{claim.id}:created",
        data={
            "report_id": str(report_id),
            "claim_id": str(claim.id),
            "action": "CLAIM_CREATED",
        },
    )
    await db.refresh(claim)
    return {
        "id": str(claim.id),
        "report_id": str(claim.report_id),
        "status": claim.status.value,
    }


@router.get("/lost-found/reports/{report_id}")
async def get_report(
    report_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Return report."""
    report = await db.get(LostFoundReport, report_id)
    if report is None:
        raise error(404, "REPORT_NOT_FOUND", "Lost & Found report does not exist.")
    ensure_resource_campus(user, report.campus_id)
    return report_dict(report)


@router.patch(
    "/lost-found/reports/{report_id}", dependencies=[Depends(write_rate_limit)]
)
async def update_report(
    report_id: UUID,
    request: Request,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Update report."""
    payload = await parse_payload(request, LostFoundUpdate)
    report = await db.get(LostFoundReport, report_id)
    if report is None:
        raise error(404, "REPORT_NOT_FOUND", "Lost & Found report does not exist.")
    ensure_resource_campus(user, report.campus_id)
    if report.reporter_user_id != user.id and user.role not in (
        UserRole.ADMIN,
        UserRole.STAFF,
    ):
        raise error(403, "INSUFFICIENT_PERMISSIONS", "You cannot modify this report.")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(report, field, value)
    await db.commit()
    await db.refresh(report)
    return report_dict(report)


@router.get("/lost-found/reports/{report_id}/claims")
async def list_claims(
    report_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List claims."""
    report = await db.get(LostFoundReport, report_id)
    if report is None:
        raise error(404, "REPORT_NOT_FOUND", "Lost & Found report does not exist.")
    ensure_resource_campus(user, report.campus_id)
    if report.reporter_user_id != user.id and user.role not in (
        UserRole.ADMIN,
        UserRole.STAFF,
    ):
        raise error(403, "INSUFFICIENT_PERMISSIONS", "You cannot view these claims.")
    result = await db.execute(
        select(LostFoundClaim)
        .where(LostFoundClaim.report_id == report_id)
        .order_by(LostFoundClaim.created_at.desc())
    )
    return [
        {
            "id": str(claim.id),
            "claimant_user_id": str(claim.claimant_user_id),
            "claimant_uid": str(claim.claimant_user_id),
            "message": claim.message,
            "evidence": claim.evidence,
            "status": claim.status.value,
            "review_note": claim.review_note,
            "reviewed_at": claim.reviewed_at,
        }
        for claim in result.scalars().all()
    ]


@router.patch(
    "/lost-found/claims/{claim_id}/review", dependencies=[Depends(write_rate_limit)]
)
async def review_claim(
    claim_id: UUID,
    request: Request,
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF)),
    db: AsyncSession = Depends(get_db),
):
    """Perform the review claim operation."""
    payload = await parse_payload(request, ClaimReview)
    result = await db.execute(
        select(LostFoundClaim).where(LostFoundClaim.id == claim_id).with_for_update()
    )
    claim = result.scalar_one_or_none()
    if claim is None:
        raise error(404, "CLAIM_NOT_FOUND", "Claim does not exist.")
    ensure_resource_campus(user, claim.campus_id)
    if claim.status not in (ClaimStatus.PENDING, ClaimStatus.DISPUTED):
        raise error(409, "CLAIM_STATE", "Claim has already been reviewed.")
    claim.status = payload.decision
    claim.reviewer_user_id = user.id
    claim.review_note = payload.review_note
    claim.reviewed_at = datetime.now(timezone.utc)
    report = await db.get(LostFoundReport, claim.report_id)
    if report and payload.decision == ClaimStatus.APPROVED:
        report.status = ReportStatus.RESOLVED
    await db.commit()
    await persist_notification_safely(
        db,
        user_id=claim.claimant_user_id,
        notification_type=NotificationType.SYSTEM,
        title="Lost & Found claim reviewed",
        body=(
            f"Your claim for {report.item_title if report else 'a reported item'} "
            f"was {claim.status.value.lower()}."
        ),
        event_key=f"lost-found-claim:{claim.id}:reviewed",
        data={
            "report_id": str(claim.report_id),
            "claim_id": str(claim.id),
            "action": "CLAIM_REVIEWED",
            "status": claim.status.value,
        },
    )
    await db.refresh(claim)
    return {
        "id": str(claim.id),
        "status": claim.status.value,
        "review_note": claim.review_note,
        "reviewed_at": claim.reviewed_at,
    }


@router.post(
    "/lost-found/claims/{claim_id}/cancel", dependencies=[Depends(write_rate_limit)]
)
async def cancel_claim(
    claim_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the cancel claim operation."""
    claim = await db.get(LostFoundClaim, claim_id)
    if claim is None:
        raise error(404, "CLAIM_NOT_FOUND", "Claim does not exist.")
    ensure_resource_campus(user, claim.campus_id)
    if claim.claimant_user_id != user.id and user.role not in (
        UserRole.ADMIN,
        UserRole.STAFF,
    ):
        raise error(403, "INSUFFICIENT_PERMISSIONS", "You cannot cancel this claim.")
    if claim.status not in (ClaimStatus.PENDING, ClaimStatus.DISPUTED):
        raise error(409, "CLAIM_STATE", "Claim cannot be cancelled.")
    claim.status = ClaimStatus.CANCELLED
    await db.commit()
    await db.refresh(claim)
    return {"id": str(claim.id), "status": claim.status.value}


@router.get("/lost-found/reports/{report_id}/matches")
async def get_report_matches(
    report_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Return report matches."""
    source = await db.get(LostFoundReport, report_id)
    if source is None:
        raise error(404, "REPORT_NOT_FOUND", "Lost & Found report does not exist.")
    ensure_resource_campus(user, source.campus_id)
    candidates_result = await db.execute(
        select(LostFoundReport).where(
            LostFoundReport.campus_id == source.campus_id,
            LostFoundReport.id != source.id,
        )
    )
    source_data = report_dict(source)
    candidate_data = [report_dict(item) for item in candidates_result.scalars().all()]
    matches = find_matches(source_data, candidate_data, max_results=20)
    persisted = []
    for match in matches:
        existing = await db.execute(
            select(LostFoundMatch).where(
                LostFoundMatch.source_report_id == source.id,
                LostFoundMatch.candidate_report_id
                == UUID(str(match["candidate_report_id"])),
            )
        )
        record = existing.scalar_one_or_none()
        if record is None:
            record = LostFoundMatch(
                source_report_id=source.id,
                candidate_report_id=UUID(str(match["candidate_report_id"])),
                similarity_score=match["similarity_score"],
                confidence_score=match["confidence_score"],
                matching_factors=match["matching_factors"],
                explanation=match["explanation"],
            )
            db.add(record)
        persisted.append(
            {
                "candidate_report_id": str(record.candidate_report_id),
                "similarity_score": record.similarity_score,
                "confidence_score": record.confidence_score,
                "matching_factors": record.matching_factors,
                "explanation": record.explanation,
            }
        )
    await db.commit()
    return persisted


@router.get("/lost-found/reports/{report_id}/images")
async def list_report_images(
    report_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List report images."""
    report = await db.get(LostFoundReport, report_id)
    if report is None:
        raise error(404, "REPORT_NOT_FOUND", "Lost & Found report does not exist.")
    ensure_resource_campus(user, report.campus_id)
    result = await db.execute(
        select(LostFoundImage)
        .where(LostFoundImage.report_id == report_id)
        .order_by(LostFoundImage.created_at.desc())
    )
    images = []
    for image in result.scalars().all():
        try:
            url = build_signed_url(image.provider_file_id)
        except (ImageKitConfigurationError, ImageKitSigningError):
            raise error(
                503,
                "IMAGE_SERVICE_UNAVAILABLE",
                "Signed image URL is temporarily unavailable.",
            ) from None
        images.append(
            {
                "image_id": str(image.id),
                "signed_url": url,
                "mime_type": image.mime_type,
                "file_size": image.file_size,
            }
        )
    return {"items": images}


@router.post(
    "/lost-found/reports/{report_id}/images", dependencies=[Depends(write_rate_limit)]
)
async def upload_report_image(
    report_id: UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the upload report image operation."""
    report = await db.get(LostFoundReport, report_id)
    if report is None:
        raise error(404, "REPORT_NOT_FOUND", "Lost & Found report does not exist.")
    ensure_resource_campus(user, report.campus_id)
    if report.reporter_user_id != user.id and user.role not in (
        UserRole.ADMIN,
        UserRole.STAFF,
    ):
        raise error(
            403, "INSUFFICIENT_PERMISSIONS", "You cannot upload images to this report."
        )
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise error(413, "IMAGE_TOO_LARGE", "Image exceeds the 5 MB size limit.")
    detected = None
    extension = None
    if content.startswith(b"\xff\xd8\xff"):
        detected, extension = "image/jpeg", "jpg"
    elif content.startswith(b"\x89PNG\r\n\x1a\n"):
        detected, extension = "image/png", "png"
    elif content.startswith((b"GIF87a", b"GIF89a")):
        detected, extension = "image/gif", "gif"
    elif (
        len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP"
    ):
        detected, extension = "image/webp", "webp"
    if detected is None:
        raise error(415, "INVALID_IMAGE", "Unsupported or invalid image content.")
    try:
        client = get_imagekit_client()
        response = client.files.upload(
            file=content,
            file_name=f"{uuid4().hex}.{extension}",
            folder="/campusloop/lost-found/",
            use_unique_file_name=True,
            is_private_file=True,
        )
    except ImageKitConfigurationError:
        raise error(
            503,
            "IMAGE_SERVICE_NOT_CONFIGURED",
            "Image storage is not configured.",
        ) from None
    except (ImageKitConfigurationError, ImageKitUploadError):
        raise error(
            502,
            "IMAGE_UPLOAD_FAILED",
            "Image upload failed.",
        ) from None
    file_id = (
        response.file_id if hasattr(response, "file_id") else response.get("file_id")
    )
    file_path = (
        response.file_path
        if hasattr(response, "file_path")
        else response.get("file_path")
    )
    if not file_id or not file_path:
        raise error(
            502, "IMAGE_UPLOAD_FAILED", "Image provider returned incomplete metadata."
        )
    image = LostFoundImage(
        report_id=report_id,
        provider_file_id=file_id,
        provider_file_path=file_path,
        mime_type=detected,
        file_size=len(content),
    )
    db.add(image)
    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        try:
            client.files.delete(file_id)
        except Exception:
            logger.error(
                "ImageKit cleanup after metadata failure needs attention "
                "(report_id=%s).",
                report_id,
            )
        raise error(
            503,
            "IMAGE_METADATA_UNAVAILABLE",
            "Image metadata could not be saved.",
        ) from exc
    await db.refresh(image)
    return {
        "id": str(image.id),
        "mime_type": image.mime_type,
        "file_size": image.file_size,
    }


@router.delete(
    "/lost-found/reports/{report_id}/images/{image_id}",
    dependencies=[Depends(write_rate_limit)],
)
async def delete_report_image(
    report_id: UUID,
    image_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete report image."""
    report = await db.get(LostFoundReport, report_id)
    if report is None:
        raise error(404, "REPORT_NOT_FOUND", "Lost & Found report does not exist.")
    ensure_resource_campus(user, report.campus_id)
    if report.reporter_user_id != user.id and user.role not in (
        UserRole.ADMIN,
        UserRole.STAFF,
    ):
        raise error(403, "INSUFFICIENT_PERMISSIONS", "You cannot delete this image.")
    image = await db.get(LostFoundImage, image_id)
    if image is None or image.report_id != report_id:
        raise error(404, "IMAGE_NOT_FOUND", "Image does not exist.")
    await db.delete(image)
    await db.flush()
    try:
        get_imagekit_client().files.delete(image.provider_file_id)
    except ImageKitConfigurationError as exc:
        await db.rollback()
        raise error(
            503,
            "IMAGE_SERVICE_NOT_CONFIGURED",
            "Image storage is not configured.",
        ) from exc
    except (ImageKitConfigurationError, ImageKitDeleteError) as exc:
        await db.rollback()
        raise error(
            502,
            "IMAGE_DELETE_FAILED",
            "Image could not be deleted from storage.",
        ) from exc
    try:
        await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.error(
            "ImageKit file deletion succeeded but metadata cleanup failed "
            "(report_id=%s, image_id=%s).",
            report_id,
            image_id,
        )
        raise error(
            503,
            "IMAGE_METADATA_UNAVAILABLE",
            "Image metadata cleanup requires reconciliation.",
        ) from exc
    return {"deleted": True}


class AnnouncementCreate(BaseModel):
    """Represent AnnouncementCreate data and behavior."""

    title: str = Field(min_length=2, max_length=180)
    body: str = Field(min_length=2, max_length=20000)
    category: AnnouncementCategory = AnnouncementCategory.GENERAL
    priority: AnnouncementPriority = AnnouncementPriority.NORMAL
    target_roles: list[UserRole] = Field(default_factory=lambda: [UserRole.STUDENT])
    expires_at: datetime | None = None

    @field_validator("title", "body")
    @classmethod
    def normalize_announcement_text(cls, value: str) -> str:
        """Perform the normalize announcement text operation."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be empty.")
        return normalized

    @field_validator("target_roles")
    @classmethod
    def validate_announcement_target_roles(
        cls,
        value: list[UserRole],
    ) -> list[UserRole]:
        """Validate announcement target roles."""
        if not value:
            raise ValueError("At least one target role is required.")
        return list(dict.fromkeys(value))

    @field_validator("expires_at")
    @classmethod
    def validate_announcement_expiry(cls, value: datetime | None):
        """Validate announcement expiry."""
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Expiry datetime must include a timezone.")
            if value <= datetime.now(timezone.utc):
                raise ValueError("Expiry datetime must be in the future.")
            return value.astimezone(timezone.utc)
        return value


class AnnouncementUpdate(BaseModel):
    """Represent AnnouncementUpdate data and behavior."""

    title: str | None = Field(default=None, min_length=2, max_length=180)
    body: str | None = Field(default=None, min_length=2, max_length=20000)
    category: AnnouncementCategory | None = None
    priority: AnnouncementPriority | None = None
    target_roles: list[UserRole] | None = None
    expires_at: datetime | None = None

    @field_validator("title", "body")
    @classmethod
    def validate_announcement_text_update(cls, value: str | None):
        """Validate announcement text update."""
        if value is None:
            raise ValueError("This field cannot be null.")
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be empty.")
        return normalized

    @field_validator("category", "priority", "target_roles", mode="before")
    @classmethod
    def reject_null_announcement_updates(cls, value):
        """Perform the reject null announcement updates operation."""
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @field_validator("target_roles")
    @classmethod
    def validate_announcement_target_roles_update(
        cls,
        value: list[UserRole] | None,
    ):
        """Validate announcement target roles update."""
        if value is not None:
            if not value:
                raise ValueError("At least one target role is required.")
            return list(dict.fromkeys(value))
        return value

    @field_validator("expires_at")
    @classmethod
    def validate_announcement_expiry_update(cls, value: datetime | None):
        """Validate announcement expiry update."""
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Expiry datetime must include a timezone.")
            if value <= datetime.now(timezone.utc):
                raise ValueError("Expiry datetime must be in the future.")
            return value.astimezone(timezone.utc)
        return value

    @model_validator(mode="after")
    def validate_non_empty_announcement_update(self):
        """Validate non empty announcement update."""
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        return self


def announcement_dict(item: Announcement) -> dict:
    """Perform the announcement dict operation."""
    return {
        "id": str(item.id),
        "campus_id": str(item.campus_id),
        "title": item.title,
        "body": item.body,
        "category": item.category.value,
        "priority": item.priority.value,
        "target_roles": item.target_roles,
        "status": item.status.value,
        "published_at": item.published_at,
        "expires_at": item.expires_at,
        "created_at": item.created_at,
    }


@router.get("/announcements")
async def list_announcements(
    status_filter: AnnouncementStatus | None = Query(default=None, alias="status"),
    category: AnnouncementCategory | None = None,
    priority: AnnouncementPriority | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List announcements."""
    statement = select(Announcement)
    if user.role != UserRole.ADMIN:
        campus_id = ensure_campus(user)
        statement = statement.where(Announcement.campus_id == campus_id)
    if status_filter:
        statement = statement.where(Announcement.status == status_filter)
    if user.role != UserRole.ADMIN:
        if user.role in (UserRole.FACULTY, UserRole.STAFF):
            statement = statement.where(
                or_(
                    Announcement.status == AnnouncementStatus.PUBLISHED,
                    Announcement.created_by_user_id == user.id,
                )
            )
        else:
            statement = statement.where(
                Announcement.status == AnnouncementStatus.PUBLISHED
            )
    if category:
        statement = statement.where(Announcement.category == category)
    if priority:
        statement = statement.where(Announcement.priority == priority)
    statement = statement.order_by(
        Announcement.published_at.desc().nullslast(), Announcement.created_at.desc()
    ).limit(limit)
    result = await db.execute(statement)
    return [announcement_dict(item) for item in result.scalars().all()]


@router.post(
    "/announcements", status_code=201, dependencies=[Depends(write_rate_limit)]
)
async def create_announcement(
    request: Request,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Create announcement."""
    payload = await parse_payload(request, AnnouncementCreate)
    campus_id = ensure_campus(user) if user.role != UserRole.ADMIN else user.campus_id
    if campus_id is None:
        raise error(400, "CAMPUS_ID_REQUIRED", "A campus assignment is required.")
    data = payload.model_dump()
    data["target_roles"] = [role.value for role in data["target_roles"]]
    item = Announcement(campus_id=campus_id, created_by_user_id=user.id, **data)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return announcement_dict(item)


@router.get("/announcements/{announcement_id}")
async def get_announcement(
    announcement_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Return announcement."""
    item = await db.get(Announcement, announcement_id)
    if item is None:
        raise error(404, "ANNOUNCEMENT_NOT_FOUND", "Announcement does not exist.")
    ensure_resource_campus(user, item.campus_id)
    if (
        item.status != AnnouncementStatus.PUBLISHED
        and item.created_by_user_id != user.id
        and user.role not in (UserRole.ADMIN, UserRole.STAFF)
    ):
        raise error(404, "ANNOUNCEMENT_NOT_FOUND", "Announcement does not exist.")
    return announcement_dict(item)


@router.patch(
    "/announcements/{announcement_id}", dependencies=[Depends(write_rate_limit)]
)
async def update_announcement(
    announcement_id: UUID,
    request: Request,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Update announcement."""
    payload = await parse_payload(request, AnnouncementUpdate)
    item = await db.get(Announcement, announcement_id)
    if item is None:
        raise error(404, "ANNOUNCEMENT_NOT_FOUND", "Announcement does not exist.")
    ensure_resource_campus(user, item.campus_id)
    data = payload.model_dump(exclude_unset=True)
    if "target_roles" in data:
        data["target_roles"] = [role.value for role in data["target_roles"]]
    for field, value in data.items():
        setattr(item, field, value)
    item.updated_by_user_id = user.id
    await db.commit()
    await db.refresh(item)
    return announcement_dict(item)


@router.post(
    "/announcements/{announcement_id}/publish", dependencies=[Depends(write_rate_limit)]
)
async def publish_announcement(
    announcement_id: UUID,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Perform the publish announcement operation."""
    item = await db.get(Announcement, announcement_id)
    if item is None:
        raise error(404, "ANNOUNCEMENT_NOT_FOUND", "Announcement does not exist.")
    ensure_resource_campus(user, item.campus_id)
    item.status = AnnouncementStatus.PUBLISHED
    item.published_at = datetime.now(timezone.utc)
    item.updated_by_user_id = user.id
    await db.commit()
    await db.refresh(item)
    return announcement_dict(item)


@router.post(
    "/announcements/{announcement_id}/archive", dependencies=[Depends(write_rate_limit)]
)
async def archive_announcement(
    announcement_id: UUID,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Perform the archive announcement operation."""
    item = await db.get(Announcement, announcement_id)
    if item is None:
        raise error(404, "ANNOUNCEMENT_NOT_FOUND", "Announcement does not exist.")
    ensure_resource_campus(user, item.campus_id)
    item.status = AnnouncementStatus.ARCHIVED
    item.updated_by_user_id = user.id
    await db.commit()
    await db.refresh(item)
    return announcement_dict(item)


class EventCreate(BaseModel):
    """Represent EventCreate data and behavior."""

    title: str = Field(min_length=2, max_length=180)
    description: str = Field(min_length=2, max_length=20000)
    category: EventCategory = EventCategory.OTHER
    location: str = Field(min_length=2, max_length=250)
    starts_at: datetime
    ends_at: datetime
    registration_deadline: datetime | None = None
    capacity: int | None = Field(default=None, ge=1, le=100000)
    target_roles: list[UserRole] = Field(default_factory=lambda: [UserRole.STUDENT])


class EventUpdate(BaseModel):
    """Represent EventUpdate data and behavior."""

    title: str | None = Field(default=None, min_length=2, max_length=180)
    description: str | None = Field(default=None, min_length=2, max_length=20000)
    category: EventCategory | None = None
    location: str | None = Field(default=None, min_length=2, max_length=250)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    registration_deadline: datetime | None = None
    capacity: int | None = Field(default=None, ge=1, le=100000)
    target_roles: list[UserRole] | None = None


def event_dict(item: Event) -> dict:
    """Perform the event dict operation."""
    return {
        "id": str(item.id),
        "campus_id": str(item.campus_id),
        "title": item.title,
        "description": item.description,
        "category": item.category.value,
        "location": item.location,
        "starts_at": item.starts_at,
        "ends_at": item.ends_at,
        "registration_deadline": item.registration_deadline,
        "capacity": item.capacity,
        "registered_count": item.registered_count,
        "target_roles": item.target_roles,
        "status": item.status.value,
        "created_at": item.created_at,
    }


@router.get("/events")
async def list_events(
    status_filter: EventStatus | None = Query(default=None, alias="status"),
    category: EventCategory | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List events."""
    statement = select(Event)
    if user.role != UserRole.ADMIN:
        campus_id = ensure_campus(user)
        statement = statement.where(Event.campus_id == campus_id)
    if status_filter:
        statement = statement.where(Event.status == status_filter)
    if user.role != UserRole.ADMIN:
        if user.role in (UserRole.FACULTY, UserRole.STAFF):
            statement = statement.where(
                or_(
                    Event.status == EventStatus.PUBLISHED,
                    Event.created_by_user_id == user.id,
                )
            )
        else:
            statement = statement.where(Event.status == EventStatus.PUBLISHED)
    if category:
        statement = statement.where(Event.category == category)
    statement = statement.order_by(Event.starts_at.asc()).limit(limit)
    result = await db.execute(statement)
    return [event_dict(item) for item in result.scalars().all()]


@router.post("/events", status_code=201, dependencies=[Depends(write_rate_limit)])
async def create_event(
    request: Request,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Create event."""
    payload = await parse_payload(request, EventCreate)
    if payload.ends_at <= payload.starts_at:
        raise error(
            422, "INVALID_EVENT_TIME", "Event end time must be after start time."
        )
    campus_id = ensure_campus(user) if user.role != UserRole.ADMIN else user.campus_id
    if campus_id is None:
        raise error(400, "CAMPUS_ID_REQUIRED", "A campus assignment is required.")
    data = payload.model_dump()
    data["target_roles"] = [role.value for role in data["target_roles"]]
    item = Event(campus_id=campus_id, created_by_user_id=user.id, **data)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return event_dict(item)


@router.get("/events/{event_id}")
async def get_event(
    event_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Return event."""
    item = await db.get(Event, event_id)
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    if (
        item.status != EventStatus.PUBLISHED
        and item.created_by_user_id != user.id
        and user.role not in (UserRole.ADMIN, UserRole.STAFF)
    ):
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    return event_dict(item)


@router.patch("/events/{event_id}", dependencies=[Depends(write_rate_limit)])
async def update_event(
    event_id: UUID,
    request: Request,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Update event."""
    payload = await parse_payload(request, EventUpdate)
    item = await db.get(Event, event_id)
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    data = payload.model_dump(exclude_unset=True)
    if "target_roles" in data:
        data["target_roles"] = [role.value for role in data["target_roles"]]
    starts_at = data.get("starts_at", item.starts_at)
    ends_at = data.get("ends_at", item.ends_at)
    if ends_at <= starts_at:
        raise error(
            422, "INVALID_EVENT_TIME", "Event end time must be after start time."
        )
    for field, value in data.items():
        setattr(item, field, value)
    await db.commit()
    await db.refresh(item)
    return event_dict(item)


@router.post("/events/{event_id}/publish", dependencies=[Depends(write_rate_limit)])
async def publish_event(
    event_id: UUID,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Perform the publish event operation."""
    item = await db.get(Event, event_id)
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    item.status = EventStatus.PUBLISHED
    await db.commit()
    await db.refresh(item)
    return event_dict(item)


@router.post("/events/{event_id}/cancel", dependencies=[Depends(write_rate_limit)])
async def cancel_event(
    event_id: UUID,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Perform the cancel event operation."""
    item = await db.get(Event, event_id)
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    item.status = EventStatus.CANCELLED
    await db.commit()
    await notify_event_registrants_safely(db, item)
    await db.refresh(item)
    return event_dict(item)


@router.post("/events/{event_id}/complete", dependencies=[Depends(write_rate_limit)])
async def complete_event(
    event_id: UUID,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """Perform the complete event operation."""
    item = await db.get(Event, event_id)
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    item.status = EventStatus.COMPLETED
    await db.commit()
    await db.refresh(item)
    return event_dict(item)


@router.post(
    "/events/{event_id}/register",
    status_code=201,
    dependencies=[Depends(queue_write_rate_limit)],
)
async def register_event(
    event_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the register event operation."""
    result = await db.execute(
        select(Event).where(Event.id == event_id).with_for_update()
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    if item.status != EventStatus.PUBLISHED:
        raise error(409, "EVENT_NOT_OPEN", "Event registration is not open.")
    if (
        item.registration_deadline
        and datetime.now(timezone.utc) > item.registration_deadline
    ):
        raise error(
            409, "REGISTRATION_CLOSED", "Event registration deadline has passed."
        )
    if item.capacity is not None and item.registered_count >= item.capacity:
        raise error(409, "EVENT_CAPACITY_REACHED", "Event capacity has been reached.")
    existing = await db.execute(
        select(EventRegistration).where(
            EventRegistration.event_id == event_id,
            EventRegistration.user_id == user.id,
        )
    )
    registration = existing.scalar_one_or_none()
    if registration is not None and registration.cancelled_at is None:
        raise error(409, "DUPLICATE_REGISTRATION", "You are already registered.")
    if registration is not None:
        registration.cancelled_at = None
        registration.registered_at = datetime.now(timezone.utc)
    else:
        registration = EventRegistration(
            event_id=event_id,
            user_id=user.id,
            registered_at=datetime.now(timezone.utc),
        )
        db.add(registration)
    item.registered_count += 1
    await db.commit()
    if item.created_by_user_id != user.id:
        await persist_notification_safely(
            db,
            user_id=item.created_by_user_id,
            notification_type=NotificationType.SYSTEM,
            title="New event registration",
            body=f"A user registered for {item.title}.",
            event_key=f"event-registration:{event_id}:{user.id}",
            data={
                "event_id": str(event_id),
                "action": "EVENT_REGISTERED",
            },
        )
    await db.refresh(registration)
    return {"id": str(registration.id), "event_id": str(event_id), "registered": True}


@router.delete(
    "/events/{event_id}/register", dependencies=[Depends(queue_write_rate_limit)]
)
async def cancel_event_registration(
    event_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the cancel event registration operation."""
    result = await db.execute(
        select(Event).where(Event.id == event_id).with_for_update()
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    registration_result = await db.execute(
        select(EventRegistration)
        .where(
            EventRegistration.event_id == event_id,
            EventRegistration.user_id == user.id,
        )
        .with_for_update()
    )
    registration = registration_result.scalar_one_or_none()
    if registration is None or registration.cancelled_at is not None:
        raise error(404, "REGISTRATION_NOT_FOUND", "Registration does not exist.")
    registration.cancelled_at = datetime.now(timezone.utc)
    item.registered_count = max(0, item.registered_count - 1)
    await db.commit()
    if item.created_by_user_id != user.id:
        await persist_notification_safely(
            db,
            user_id=item.created_by_user_id,
            notification_type=NotificationType.SYSTEM,
            title="Event registration cancelled",
            body=f"A user cancelled their registration for {item.title}.",
            event_key=f"event-registration-cancelled:{event_id}:{user.id}",
            data={
                "event_id": str(event_id),
                "action": "EVENT_REGISTRATION_CANCELLED",
            },
        )
    return {"event_id": str(event_id), "registered": False}


@router.get("/events/{event_id}/registration")
async def get_event_registration(
    event_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Return event registration."""
    item = await db.get(Event, event_id)
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    result = await db.execute(
        select(EventRegistration).where(
            EventRegistration.event_id == event_id,
            EventRegistration.user_id == user.id,
        )
    )
    registration = result.scalar_one_or_none()
    return {"registered": bool(registration and registration.cancelled_at is None)}


@router.get("/events/{event_id}/attendees")
async def list_event_attendees(
    event_id: UUID,
    user: User = Depends(
        require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF, UserRole.FACULTY)
    ),
    db: AsyncSession = Depends(get_db),
):
    """List event attendees."""
    item = await db.get(Event, event_id)
    if item is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")
    ensure_resource_campus(user, item.campus_id)
    result = await db.execute(
        select(EventRegistration)
        .where(
            EventRegistration.event_id == event_id,
            EventRegistration.cancelled_at.is_(None),
        )
        .order_by(EventRegistration.registered_at.asc())
    )
    registrations = result.scalars().all()
    attendees = []
    for registration in registrations:
        attendee = await db.get(User, registration.user_id)
        attendees.append(
            {
                "uid": str(attendee.id),
                "email": attendee.email,
                "display_name": attendee.display_name,
                "registered_at": registration.registered_at,
            }
        )
    return attendees


@router.post(
    "/events/{event_id}/reconcile-registration-count",
    dependencies=[Depends(write_rate_limit)],
)
async def reconcile_event_registration_count(
    event_id: UUID,
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Perform the reconcile event registration count operation."""
    event_result = await db.execute(
        select(Event).where(Event.id == event_id).with_for_update()
    )
    event = event_result.scalar_one_or_none()
    if event is None:
        raise error(404, "EVENT_NOT_FOUND", "Event does not exist.")

    actual_count = await db.scalar(
        select(func.count(EventRegistration.id)).where(
            EventRegistration.event_id == event_id,
            EventRegistration.cancelled_at.is_(None),
        )
    )
    actual_count = actual_count or 0
    stored_count = event.registered_count
    changed = stored_count != actual_count
    if changed:
        event.registered_count = actual_count
    db.add(
        AuditLog(
            actor_user_id=user.id,
            action="EVENT_REGISTRATION_COUNT_RECONCILED",
            entity_type="event",
            entity_id=str(event_id),
            campus_id=event.campus_id,
            details={
                "stored_count": stored_count,
                "actual_count": actual_count,
                "changed": changed,
            },
        )
    )
    await db.commit()
    return {
        "event_id": str(event_id),
        "campus_id": str(event.campus_id),
        "stored_count": stored_count,
        "actual_count": actual_count,
        "changed": changed,
    }


class NotificationCreate(BaseModel):
    """Represent NotificationCreate data and behavior."""

    user_id: UUID
    type: NotificationType = NotificationType.SYSTEM
    title: str = Field(min_length=2, max_length=150)
    body: str = Field(min_length=2, max_length=5000)
    data: dict = Field(default_factory=dict)


def _decode_push_key(value: str, expected_length: int, field_name: str) -> str:
    """Perform the decode push key operation."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError(f"{field_name} must be base64url encoded.")
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except binascii.Error as exc:
        raise ValueError(f"{field_name} must be base64url encoded.") from exc
    if len(decoded) != expected_length:
        raise ValueError(f"{field_name} has an invalid length.")
    return value


class WebPushKeys(BaseModel):
    """Represent WebPushKeys data and behavior."""

    model_config = {"extra": "forbid"}

    p256dh: str = Field(min_length=1, max_length=128)
    auth: str = Field(min_length=1, max_length=64)

    @field_validator("p256dh")
    @classmethod
    def validate_p256dh(cls, value: str) -> str:
        """Validate p256dh."""
        return _decode_push_key(value, 65, "p256dh")

    @field_validator("auth")
    @classmethod
    def validate_auth(cls, value: str) -> str:
        """Validate auth."""
        return _decode_push_key(value, 16, "auth")


class WebPushSubscription(BaseModel):
    """Represent WebPushSubscription data and behavior."""

    model_config = {"extra": "forbid"}

    endpoint: str = Field(min_length=1, max_length=2048)
    expiration_time: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("expirationTime", "expiration_time"),
        serialization_alias="expirationTime",
    )
    keys: WebPushKeys

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        """Validate endpoint."""
        parsed = urlsplit(value)
        hostname = (parsed.hostname or "").lower()
        allowed_host = (
            hostname == "fcm.googleapis.com"
            or hostname == "updates.push.services.mozilla.com"
            or hostname == "web.push.apple.com"
            or hostname.endswith(".notify.windows.com")
        )
        if (
            parsed.scheme != "https"
            or not allowed_host
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.port not in (None, 443)
        ):
            raise ValueError("Push endpoint must use an approved HTTPS push service.")
        return value


class DeviceCreate(BaseModel):
    """Represent DeviceCreate data and behavior."""

    model_config = {"extra": "forbid"}

    device_id: UUID | None = None
    token: str | None = Field(default=None, min_length=10, max_length=4096)
    subscription: WebPushSubscription | None = None
    platform: DevicePlatform

    @model_validator(mode="after")
    def validate_registration(self):
        """Validate registration."""
        if (self.token is None) == (self.subscription is None):
            raise ValueError(
                "Provide exactly one device token or Web Push subscription."
            )
        if self.subscription is not None and self.platform != DevicePlatform.WEB:
            raise ValueError("Web Push subscriptions require the WEB platform.")
        return self


class PreferencesUpdate(BaseModel):
    """Represent PreferencesUpdate data and behavior."""

    push_enabled: bool | None = None
    enabled_types: dict[NotificationType, bool] | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        """Validate changes."""
        if not self.model_fields_set:
            raise ValueError("At least one preference must be provided.")
        if any(
            getattr(self, field_name) is None for field_name in self.model_fields_set
        ):
            raise ValueError("Preference values cannot be null.")
        return self


def notification_dict(item: Notification) -> dict:
    """Perform the notification dict operation."""
    return {
        "id": str(item.id),
        "type": item.type.value,
        "title": item.title,
        "body": item.body,
        "data": item.data,
        "is_read": item.is_read,
        "read_at": item.read_at,
        "created_at": item.created_at,
    }


@router.get("/notifications")
async def list_notifications(
    limit: int = Query(default=20, ge=1, le=100),
    unread_only: bool = False,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List notifications."""
    user_notifications = select(Notification).where(Notification.user_id == user.id)
    statement = user_notifications
    if unread_only:
        statement = statement.where(Notification.is_read == False)
    statement = statement.order_by(Notification.created_at.desc()).limit(limit)
    result = await db.execute(statement)
    items = [notification_dict(item) for item in result.scalars().all()]
    total = await db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user.id)
    )
    unread_total = await db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.is_read == False,
        )
    )
    return {
        "items": items,
        "unread_count": unread_total or 0,
        "total": total or 0,
    }


@router.get("/notifications/push-status")
async def notification_push_status(
    _: User = Depends(get_auth_v2_user),
):
    """Perform the notification push status operation."""
    return notification_provider_status(settings)


@router.get("/notifications/unread-count")
async def unread_count(
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the unread count operation."""
    result = await db.execute(
        select(Notification).where(
            Notification.user_id == user.id,
            Notification.is_read == False,
        )
    )
    return {"unread_count": len(result.scalars().all())}


@router.patch(
    "/notifications/{notification_id}/read", dependencies=[Depends(write_rate_limit)]
)
async def mark_notification_read(
    notification_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the mark notification read operation."""
    item = await db.get(Notification, notification_id)
    if item is None or item.user_id != user.id:
        raise error(404, "NOTIFICATION_NOT_FOUND", "Notification does not exist.")
    if not item.is_read:
        item.is_read = True
        item.read_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(item)
    return notification_dict(item)


@router.patch("/notifications/read-all", dependencies=[Depends(write_rate_limit)])
async def mark_all_notifications_read(
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the mark all notifications read operation."""
    result = await db.execute(
        select(Notification).where(
            Notification.user_id == user.id,
            Notification.is_read == False,
        )
    )
    now = datetime.now(timezone.utc)
    count = 0
    for item in result.scalars().all():
        item.is_read = True
        item.read_at = now
        count += 1
    await db.commit()
    return {"updated": count}


@router.post(
    "/notifications", status_code=201, dependencies=[Depends(write_rate_limit)]
)
async def create_notification(
    request: Request,
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN, UserRole.STAFF)),
    db: AsyncSession = Depends(get_db),
):
    """Create notification."""
    payload = await parse_payload(request, NotificationCreate)
    target = await db.get(User, payload.user_id)
    if target is None:
        raise error(404, "USER_NOT_FOUND", "User does not exist.")
    if user.role != UserRole.ADMIN:
        ensure_resource_campus(user, target.campus_id)
    event_key = (
        f"{payload.type.value}:{payload.user_id}:"
        f"{sha256(payload.body.encode()).hexdigest()[:24]}"
    )
    existing = await db.execute(
        select(Notification).where(Notification.event_key == event_key)
    )
    if existing.scalar_one_or_none() is not None:
        raise error(409, "DUPLICATE_NOTIFICATION", "Notification already exists.")
    item = Notification(
        user_id=target.id,
        type=payload.type,
        title=payload.title,
        body=payload.body,
        event_key=event_key,
        data=payload.data,
    )
    db.add(item)
    await db.flush()
    db.add(
        NotificationOutbox(
            notification_id=item.id,
            status="PENDING",
            next_attempt_at=datetime.now(timezone.utc),
            max_attempts=5,
        )
    )
    await db.commit()
    await db.refresh(item)
    return notification_dict(item)


@router.post(
    "/notifications/devices", status_code=201, dependencies=[Depends(write_rate_limit)]
)
async def register_device(
    request: Request,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the register device operation."""
    payload = await parse_payload(request, DeviceCreate)
    is_web_push = payload.subscription is not None
    if is_web_push and not web_push_registration_enabled(settings):
        raise error(
            503,
            "WEB_PUSH_NOT_CONFIGURED",
            "Web Push registration is not configured on this API.",
        )
    if not is_web_push and not settings.FCM_ENABLED:
        raise error(
            503,
            "FCM_DISABLED",
            "FCM device registration is not enabled.",
        )

    provider = (
        DeviceProvider.WEB_PUSH.value if is_web_push else DeviceProvider.FCM.value
    )
    identity = (
        payload.subscription.endpoint
        if payload.subscription is not None
        else payload.token
    )
    token_hash = sha256(identity.encode()).hexdigest()
    try:
        encrypted_value = encrypt_device_token(
            payload.token
            if payload.token is not None
            else payload.subscription.model_dump_json(
                by_alias=True,
            )
        )
    except DeviceTokenEncryptionError as exc:
        raise error(
            503,
            "DEVICE_SUBSCRIPTION_STORAGE_UNAVAILABLE",
            str(exc),
        ) from exc
    result = await db.execute(
        select(UserDevice).where(UserDevice.token_hash == token_hash)
    )
    token_device = result.scalar_one_or_none()
    if payload.device_id:
        device = await db.get(UserDevice, payload.device_id)
        if device is None or device.user_id != user.id:
            raise error(404, "DEVICE_NOT_FOUND", "Device does not exist.")
        if token_device is not None and token_device.id != device.id:
            raise error(
                409, "DEVICE_TOKEN_IN_USE", "Device token is already registered."
            )
    else:
        device = token_device

    if device is not None:
        if device.user_id != user.id:
            raise error(
                409,
                "DEVICE_TOKEN_IN_USE",
                "Device token is registered to another account.",
            )
        device.token_hash = token_hash
        device.platform = payload.platform
        device.provider = provider
        device.is_active = True
        device.encrypted_token = encrypted_value if not is_web_push else None
        device.encrypted_subscription = encrypted_value if is_web_push else None
        device.last_seen_at = datetime.now(timezone.utc)
    else:
        device = UserDevice(
            user_id=user.id,
            token_hash=token_hash,
            provider=provider,
            platform=payload.platform,
            encrypted_token=encrypted_value if not is_web_push else None,
            encrypted_subscription=encrypted_value if is_web_push else None,
            last_seen_at=datetime.now(timezone.utc),
        )
        db.add(device)
    await db.commit()
    await db.refresh(device)
    return {
        "device_id": str(device.id),
        "platform": device.platform.value,
        "provider": device.provider,
        "is_active": device.is_active,
    }


@router.get("/notifications/devices")
async def list_devices(
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List devices."""
    result = await db.execute(
        select(UserDevice)
        .where(UserDevice.user_id == user.id)
        .order_by(UserDevice.created_at.desc())
    )
    items = [
        {
            "device_id": str(device.id),
            "platform": device.platform.value,
            "provider": device.provider,
            "is_active": device.is_active,
        }
        for device in result.scalars().all()
    ]
    return {"items": items, "total": len(items)}


@router.delete(
    "/notifications/devices/{device_id}", dependencies=[Depends(write_rate_limit)]
)
async def remove_device(
    device_id: UUID,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Remove device."""
    device = await db.get(UserDevice, device_id)
    if device is None or device.user_id != user.id:
        raise error(404, "DEVICE_NOT_FOUND", "Device does not exist.")
    await db.delete(device)
    await db.commit()
    return {"deleted": True}


@router.get("/notifications/preferences")
async def get_preferences(
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Return preferences."""
    result = await db.execute(
        select(NotificationPreferences).where(
            NotificationPreferences.user_id == user.id
        )
    )
    preferences = result.scalar_one_or_none()
    if preferences is None:
        return {"push_enabled": True, "enabled_types": {}}
    return {
        "push_enabled": preferences.push_enabled,
        "enabled_types": preferences.enabled_types,
    }


@router.patch("/notifications/preferences", dependencies=[Depends(write_rate_limit)])
async def update_preferences(
    request: Request,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Update preferences."""
    payload = await parse_payload(request, PreferencesUpdate)
    result = await db.execute(
        select(NotificationPreferences).where(
            NotificationPreferences.user_id == user.id
        )
    )
    preferences = result.scalar_one_or_none()
    if preferences is None:
        preferences = NotificationPreferences(
            user_id=user.id,
            push_enabled=payload.push_enabled
            if payload.push_enabled is not None
            else True,
            enabled_types={
                key.value: value for key, value in (payload.enabled_types or {}).items()
            },
        )
        db.add(preferences)
    else:
        if payload.push_enabled is not None:
            preferences.push_enabled = payload.push_enabled
        if payload.enabled_types is not None:
            preferences.enabled_types = {
                **preferences.enabled_types,
                **{key.value: value for key, value in payload.enabled_types.items()},
            }
    await db.commit()
    await db.refresh(preferences)
    return {
        "push_enabled": preferences.push_enabled,
        "enabled_types": preferences.enabled_types,
    }


@router.post(
    "/notifications/admin/outbox/process",
    dependencies=[Depends(write_rate_limit)],
)
async def process_notification_outbox_batch(
    batch_size: int = Query(
        default=settings.NOTIFICATION_OUTBOX_BATCH_SIZE,
        ge=1,
        le=settings.NOTIFICATION_OUTBOX_BATCH_SIZE,
    ),
    _: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
):
    """Process notification outbox batch."""
    if not configured_notification_providers(settings):
        raise error(
            503,
            "NO_PUSH_PROVIDER_CONFIGURED",
            "No delivery provider is configured in this process; use the notification worker.",
        )
    try:
        return await process_postgres_notification_outbox(batch_size)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        # Provider worker failures are isolated here to return a stable API error.
        logger.error(
            "PostgreSQL notification outbox batch failed error_type=%s",
            type(exc).__name__,
        )
        raise error(
            503,
            "NOTIFICATION_OUTBOX_UNAVAILABLE",
            "Notification delivery processing is temporarily unavailable.",
        ) from exc
