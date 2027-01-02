"""Notification persistence and retrieval using Firestore."""

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from firebase_admin import firestore, messaging
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import AlreadyExists

from app.core.config import settings
from app.modules.notifications.fcm_provider import FCMDisabledError
from app.core.device_tokens import (
    DeviceTokenEncryptionError,
    decrypt_device_token,
    encrypt_device_token,
)
from app.core.firebase import get_firebase_app
from app.core.firestore_pagination import (
    InvalidPaginationCursorError,
    apply_document_id_cursor,
)
from app.database.firestore import get_firestore_client
from app.modules.notifications.schemas import (
    DeviceRegisterRequest,
    NotificationCreate,
    NotificationType,
    NotificationPreferencesUpdate,
)


NOTIFICATIONS_COLLECTION = "notifications"
PREFERENCES_COLLECTION = "notification_preferences"
DELIVERY_COLLECTION = "notification_deliveries"
OUTBOX_COLLECTION = "notification_outbox"
OUTBOX_PENDING = "PENDING"
OUTBOX_PROCESSING = "PROCESSING"
OUTBOX_SENT = "SENT"
OUTBOX_FAILED = "FAILED"
OUTBOX_SUPPRESSED = "SUPPRESSED"


class PushDeliveryError(Exception):
    """A safe, classified failure from FCM delivery."""

    def __init__(self, *, retryable: bool, code: str):
        super().__init__(code)
        self.retryable = retryable
        self.code = code


class NotificationNotFoundError(Exception):
    """Raised when a notification does not exist or is not owned by a user."""


def notification_document_id(
    user_id: str,
    event_key: str,
) -> str:
    """Generate a stable ID to prevent duplicate event notifications."""

    value = f"{user_id}:{event_key}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def serialize_notification(
    notification_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    """Convert a Firestore notification into API response data."""

    return {
        "id": notification_id,
        "type": data["type"],
        "title": data["title"],
        "body": data["body"],
        "data": data.get("data", {}),
        "is_read": data.get("isRead", False),
        "created_at": data["createdAt"],
        "read_at": data.get("readAt"),
    }


def create_notification_with_status(
    notification_data: NotificationCreate,
) -> tuple[dict[str, Any], bool]:
    """Atomically create an in-app notification and its durable push job."""

    db = get_firestore_client()

    notification_id = notification_document_id(
        notification_data.user_id,
        notification_data.event_key,
    )

    notification_ref = db.collection(NOTIFICATIONS_COLLECTION).document(notification_id)
    outbox_ref = db.collection(OUTBOX_COLLECTION).document(notification_id)

    now = datetime.now(timezone.utc)
    document_data = {
        "userId": notification_data.user_id,
        "type": notification_data.type.value,
        "title": notification_data.title,
        "body": notification_data.body,
        "data": notification_data.data,
        "isRead": False,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "readAt": None,
    }

    outbox_data = {
        "notificationId": notification_id,
        "userId": notification_data.user_id,
        "status": OUTBOX_PENDING,
        "attempts": 0,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
        "nextAttemptAt": now,
        "claimedAt": None,
        "claimToken": None,
        "lastErrorCode": None,
    }
    created = False
    transaction = db.transaction()

    @firestore.transactional
    def create_transaction(tx):
        """Create transaction."""
        nonlocal created
        created = False
        existing_notification = notification_ref.get(transaction=tx)
        existing_outbox = outbox_ref.get(transaction=tx)
        if existing_notification.exists:
            return

        tx.set(notification_ref, document_data)
        if not existing_outbox.exists:
            tx.set(outbox_ref, outbox_data)
        created = True

    create_transaction(transaction)

    snapshot = notification_ref.get()

    if not snapshot.exists:
        raise RuntimeError("Notification creation could not be verified.")

    notification = serialize_notification(
        snapshot.id,
        snapshot.to_dict(),
    )

    return notification, created


def create_notification(
    notification_data: NotificationCreate,
) -> dict[str, Any]:
    """Create an in-app notification once per user and event key."""

    notification, _ = create_notification_with_status(notification_data)
    return notification


def create_notification_safely(
    notification_data: NotificationCreate,
) -> dict[str, Any] | None:
    """
    Create an in-app notification and durable push job only once per event.

    Notification failures must never interrupt queue operations.
    """

    try:
        notification, _created = create_notification_with_status(notification_data)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.exception("Queue event notification could not be delivered.")
        return None

    # FCM is delivered by the bounded outbox worker, never in the request path.
    return notification


def list_notifications(
    user_id: str,
    limit: int = 20,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List the newest notifications belonging to one user."""

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Notification limit must be between 1 and 100.")

    db = get_firestore_client()

    query = (
        db.collection(NOTIFICATIONS_COLLECTION)
        .where("userId", "==", user_id)
        .order_by(
            "createdAt",
            direction=firestore.Query.DESCENDING,
        )
        .order_by(
            "__name__",
            direction=firestore.Query.DESCENDING,
        )
    )
    if start_after is not None:
        cursor = db.collection(NOTIFICATIONS_COLLECTION).document(start_after).get()
        cursor_data = cursor.to_dict() if cursor.exists else None
        if cursor_data is None or cursor_data.get("userId") != user_id:
            raise InvalidPaginationCursorError(
                "Pagination cursor is invalid for this query."
            )
        query = query.start_after(cursor)

    snapshots = query.limit(limit).stream()

    return [
        serialize_notification(
            snapshot.id,
            snapshot.to_dict(),
        )
        for snapshot in snapshots
    ]


def count_notifications(user_id: str) -> int:
    """Count all notifications belonging to one user."""

    db = get_firestore_client()

    aggregation = (
        db.collection(NOTIFICATIONS_COLLECTION).where("userId", "==", user_id).count()
    )

    result = aggregation.get()
    return int(result[0][0].value)


def get_unread_notification_count(user_id: str) -> int:
    """Count unread notifications belonging to one user."""

    db = get_firestore_client()

    aggregation = (
        db.collection(NOTIFICATIONS_COLLECTION)
        .where("userId", "==", user_id)
        .where("isRead", "==", False)
        .count()
    )

    result = aggregation.get()
    return int(result[0][0].value)


def mark_notification_as_read(
    user_id: str,
    notification_id: str,
) -> dict[str, Any]:
    """Mark a notification as read after verifying ownership."""

    db = get_firestore_client()

    notification_ref = db.collection(NOTIFICATIONS_COLLECTION).document(notification_id)

    snapshot = notification_ref.get()

    if not snapshot.exists or snapshot.to_dict().get("userId") != user_id:
        raise NotificationNotFoundError("Notification does not exist.")

    notification_data = snapshot.to_dict()

    if not notification_data.get("isRead", False):
        notification_ref.update(
            {
                "isRead": True,
                "readAt": firestore.SERVER_TIMESTAMP,
            }
        )
        notification_data["isRead"] = True
        notification_data["readAt"] = firestore.SERVER_TIMESTAMP

        updated_snapshot = notification_ref.get()

        if updated_snapshot.exists:
            notification_data = updated_snapshot.to_dict()

    return serialize_notification(
        notification_id,
        notification_data,
    )


def mark_all_notifications_as_read(user_id: str) -> int:
    """Mark all unread notifications of a user as read in batches."""

    db = get_firestore_client()
    updated_count = 0

    while True:
        snapshots = list(
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("userId", "==", user_id)
            .where("isRead", "==", False)
            .limit(500)
            .stream()
        )

        if not snapshots:
            break

        batch = db.batch()

        for snapshot in snapshots:
            batch.update(
                snapshot.reference,
                {
                    "isRead": True,
                    "readAt": firestore.SERVER_TIMESTAMP,
                },
            )

        batch.commit()
        updated_count += len(snapshots)

    return updated_count


# Device token management

DEVICES_COLLECTION = "user_devices"


class DeviceNotFoundError(Exception):
    """Raised when a device does not exist or is not owned by a user."""


def device_document_id(token: str) -> str:
    """Generate a deterministic document ID from an FCM token."""

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def serialize_device(device_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Serialize a device without exposing its FCM token."""

    return {
        "device_id": device_id,
        "platform": data["platform"],
        "is_active": data.get("isActive", True),
    }


def _reactivate_device(
    device_ref: Any,
    platform: str,
    token_hash: str,
    encrypted_token: str,
) -> None:
    """Update a device atomically and reactivate it."""

    device_ref.update(
        {
            "platform": platform,
            "isActive": True,
            "tokenHash": token_hash,
            "encryptedToken": encrypted_token,
            "token": firestore.DELETE_FIELD,
            "updatedAt": firestore.SERVER_TIMESTAMP,
            "lastSeenAt": firestore.SERVER_TIMESTAMP,
        }
    )


def register_device(
    user_id: str,
    device_data: DeviceRegisterRequest,
) -> dict[str, Any]:
    """Register or update an FCM device token."""

    if not settings.FCM_ENABLED:
        raise FCMDisabledError("FCM device registration is disabled.")

    db = get_firestore_client()

    device_id = device_document_id(device_data.token)
    encrypted_token = encrypt_device_token(device_data.token)

    device_ref = db.collection(DEVICES_COLLECTION).document(device_id)

    existing = device_ref.get()

    if existing.exists:
        existing_data = existing.to_dict()

        if existing_data.get("userId") != user_id:
            raise ValueError("This device token is already registered.")
        _reactivate_device(
            device_ref,
            device_data.platform.value,
            device_id,
            encrypted_token,
        )
    else:
        try:
            device_ref.create(
                {
                    "userId": user_id,
                    "tokenHash": device_id,
                    "encryptedToken": encrypted_token,
                    "platform": device_data.platform.value,
                    "isActive": True,
                    "createdAt": firestore.SERVER_TIMESTAMP,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                    "lastSeenAt": firestore.SERVER_TIMESTAMP,
                }
            )
        except AlreadyExists as exc:
            # The deterministic document was created concurrently.
            conflicting = device_ref.get()
            if not conflicting.exists or conflicting.to_dict().get("userId") != user_id:
                raise ValueError("This device token is already registered.") from exc
            _reactivate_device(
                device_ref,
                device_data.platform.value,
                device_id,
                encrypted_token,
            )

    snapshot = device_ref.get()

    if not snapshot.exists:
        raise RuntimeError("Device registration could not be verified.")

    return serialize_device(snapshot.id, snapshot.to_dict())


def list_user_devices(
    user_id: str,
    limit: int = 50,
    start_after: str | None = None,
) -> list[dict[str, Any]]:
    """List active and inactive devices belonging to a user."""

    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Device limit must be between 1 and 100.")

    db = get_firestore_client()

    query = db.collection(DEVICES_COLLECTION).where("userId", "==", user_id)
    query = apply_document_id_cursor(
        query,
        db,
        DEVICES_COLLECTION,
        start_after,
        lambda data: data.get("userId") == user_id,
    )
    snapshots = query.limit(limit).stream()

    return [serialize_device(snapshot.id, snapshot.to_dict()) for snapshot in snapshots]


def remove_device(user_id: str, device_id: str) -> None:
    """Remove a device only after verifying its ownership."""

    db = get_firestore_client()

    device_ref = db.collection(DEVICES_COLLECTION).document(device_id)

    snapshot = device_ref.get()

    if not snapshot.exists or snapshot.to_dict().get("userId") != user_id:
        raise DeviceNotFoundError("Device does not exist.")

    device_ref.delete()


logger = logging.getLogger(__name__)


def _deactivate_device(device_id: str) -> bool:
    """Deactivate an invalid FCM token without exposing its value."""

    try:
        db = get_firestore_client()
        db.collection(DEVICES_COLLECTION).document(device_id).update(
            {
                "isActive": False,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            }
        )
        return True
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.exception(
            "Failed to deactivate invalid FCM device (%s).",
            type(exc).__name__,
        )
        return False


def _delivery_document_id(
    notification_id: str,
    device_id: str,
) -> str:
    """Generate a stable ID for a notification/device delivery record."""

    value = f"{notification_id}:{device_id}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _delivery_was_sent(
    db: Any,
    notification_id: str,
    device_id: str,
) -> bool:
    """Perform the delivery was sent operation."""
    snapshot = (
        db.collection(DELIVERY_COLLECTION)
        .document(_delivery_document_id(notification_id, device_id))
        .get()
    )
    return bool(snapshot.exists and (snapshot.to_dict() or {}).get("status") == "SENT")


def _record_delivery_status(
    db: Any,
    notification_id: str,
    device_id: str,
    user_id: str,
    notification_type: str | None,
    status: str,
    failure_code: str | None = None,
) -> None:
    """Persist a delivery status without storing tokens or exception text."""

    if not notification_id:
        return

    try:
        delivery_data = {
            "notificationId": notification_id,
            "userId": user_id,
            "deviceId": device_id,
            "notificationType": notification_type,
            "status": status,
            "updatedAt": firestore.SERVER_TIMESTAMP,
        }

        if status == "ATTEMPTED":
            delivery_data["attemptedAt"] = firestore.SERVER_TIMESTAMP
            delivery_data["sentAt"] = None
            delivery_data["failureCode"] = None
        elif status == "SENT":
            delivery_data["sentAt"] = firestore.SERVER_TIMESTAMP
            delivery_data["failureCode"] = None
        elif status == "FAILED":
            delivery_data["failureCode"] = failure_code or "UNEXPECTED_ERROR"

        (
            db.collection(DELIVERY_COLLECTION)
            .document(_delivery_document_id(notification_id, device_id))
            .set(delivery_data, merge=True)
        )
    except Exception as exc:  # pylint: disable=broad-exception-caught
        logger.exception(
            "Could not persist notification delivery status (%s).",
            type(exc).__name__,
        )


def send_push_notification(
    user_id: str,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    notification_id: str | None = None,
    notification_type: str | None = None,
    raise_on_failure: bool = False,
) -> dict[str, int]:
    """
    Send a push notification to all active devices of a user.

    Delivery errors are isolated per device and never propagated to
    the caller. Invalid registration tokens are deactivated.
    """

    result = {
        "attempted": 0,
        "sent": 0,
        "failed": 0,
        "deactivated": 0,
    }
    if not settings.FCM_ENABLED:
        if raise_on_failure:
            raise PushDeliveryError(retryable=False, code="FCM_DISABLED")
        return result

    retryable_failure = False

    try:
        db = get_firestore_client()
        devices = (
            db.collection(DEVICES_COLLECTION)
            .where("userId", "==", user_id)
            .where("isActive", "==", True)
            .stream()
        )
    except Exception as exc:  # pylint: disable=broad-exception-caught
        if raise_on_failure:
            raise PushDeliveryError(
                retryable=True,
                code="DEVICE_LOOKUP_FAILED",
            ) from exc
        logger.error(
            "Could not retrieve active FCM devices (%s).",
            type(exc).__name__,
        )
        return result

    firebase_app = None

    for device in devices:
        if notification_id:
            try:
                if _delivery_was_sent(db, notification_id, device.id):
                    continue
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.warning(
                    "Could not check prior notification delivery (%s).",
                    type(exc).__name__,
                )

        device_data = device.to_dict() or {}
        try:
            encrypted_token = device_data.get("encryptedToken")
            token = (
                decrypt_device_token(encrypted_token)
                if encrypted_token
                else device_data.get("token")
            )
        except DeviceTokenEncryptionError as error:
            result["failed"] += 1
            retryable_failure = True
            if notification_id:
                _record_delivery_status(
                    db,
                    notification_id,
                    device.id,
                    user_id,
                    notification_type,
                    "FAILED",
                    "TOKEN_DECRYPTION_FAILED",
                )
            logger.error(
                "Could not decrypt FCM device token (%s).",
                type(error).__name__,
            )
            continue

        if not token:
            result["failed"] += 1
            if notification_id:
                _record_delivery_status(
                    db,
                    notification_id,
                    device.id,
                    user_id,
                    notification_type,
                    "FAILED",
                    "MISSING_TOKEN",
                )
            continue

        result["attempted"] += 1
        if notification_id:
            _record_delivery_status(
                db,
                notification_id,
                device.id,
                user_id,
                notification_type,
                "ATTEMPTED",
            )

        try:
            if firebase_app is None:
                firebase_app = get_firebase_app()

            message = messaging.Message(
                notification=messaging.Notification(
                    title=title,
                    body=body,
                ),
                data={
                    str(key): str(value)
                    for key, value in (data or {}).items()
                    if value is not None
                },
                token=token,
            )

            messaging.send(message, app=firebase_app)
            result["sent"] += 1
            if notification_id:
                _record_delivery_status(
                    db,
                    notification_id,
                    device.id,
                    user_id,
                    notification_type,
                    "SENT",
                )

        except (
            messaging.UnregisteredError,
            messaging.SenderIdMismatchError,
        ) as error:
            result["failed"] += 1
            failure_code = (
                "UNREGISTERED"
                if isinstance(error, messaging.UnregisteredError)
                else "SENDER_ID_MISMATCH"
            )
            if notification_id:
                _record_delivery_status(
                    db,
                    notification_id,
                    device.id,
                    user_id,
                    notification_type,
                    "FAILED",
                    failure_code,
                )

            if _deactivate_device(device.id):
                result["deactivated"] += 1

            logger.warning(
                "Deactivated invalid FCM device (%s).",
                type(error).__name__,
            )

        except FirebaseError as error:
            result["failed"] += 1
            retryable_failure = True
            if notification_id:
                _record_delivery_status(
                    db,
                    notification_id,
                    device.id,
                    user_id,
                    notification_type,
                    "FAILED",
                    "FIREBASE_ERROR",
                )
            logger.error(
                "FCM delivery failed (%s).",
                type(error).__name__,
            )

        except Exception as error:  # pylint: disable=broad-exception-caught
            result["failed"] += 1
            retryable_failure = True
            if notification_id:
                _record_delivery_status(
                    db,
                    notification_id,
                    device.id,
                    user_id,
                    notification_type,
                    "FAILED",
                    "UNEXPECTED_ERROR",
                )
            logger.error(
                "Unexpected FCM delivery failure (%s).",
                type(error).__name__,
            )

    if raise_on_failure and result["failed"]:
        raise PushDeliveryError(
            retryable=retryable_failure,
            code=(
                "PUSH_TEMPORARY_FAILURE"
                if retryable_failure
                else "PUSH_PERMANENT_FAILURE"
            ),
        )

    return result


def _eligible_timestamp(value: Any, cutoff: datetime) -> bool:
    """Perform the eligible timestamp operation."""
    if not isinstance(value, datetime):
        return False
    if value.tzinfo is None or value.utcoffset() is None:
        value = value.replace(tzinfo=timezone.utc)
    return value <= cutoff


def claim_outbox_job(
    job_ref: Any,
    *,
    now: datetime,
    stale_before: datetime,
) -> tuple[dict[str, Any] | None, bool]:
    """Claim an eligible job once, or terminally fail an exhausted job."""
    db = get_firestore_client()
    transaction = db.transaction()
    claimed: dict[str, Any] | None = None
    exhausted = False
    claim_token = uuid4().hex

    @firestore.transactional
    def claim_transaction(tx):
        """Perform the claim transaction operation."""
        nonlocal claimed, exhausted
        claimed = None
        exhausted = False
        snapshot = job_ref.get(transaction=tx)
        if not snapshot.exists:
            return

        job = snapshot.to_dict() or {}
        status_value = job.get("status")
        eligible = (
            status_value == OUTBOX_PENDING
            and _eligible_timestamp(job.get("nextAttemptAt"), now)
        ) or (
            status_value == OUTBOX_PROCESSING
            and _eligible_timestamp(job.get("claimedAt"), stale_before)
        )
        if not eligible:
            return

        attempts = job.get("attempts", 0)
        attempts = (
            attempts
            if isinstance(attempts, int)
            and not isinstance(attempts, bool)
            and attempts >= 0
            else 0
        )
        if attempts >= settings.NOTIFICATION_OUTBOX_MAX_ATTEMPTS:
            tx.update(
                job_ref,
                {
                    "status": OUTBOX_FAILED,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                    "claimedAt": None,
                    "claimToken": None,
                    "lastErrorCode": "MAX_ATTEMPTS_EXCEEDED",
                },
            )
            exhausted = True
            return

        attempts += 1
        tx.update(
            job_ref,
            {
                "status": OUTBOX_PROCESSING,
                "attempts": attempts,
                "claimedAt": now,
                "claimToken": claim_token,
                "updatedAt": firestore.SERVER_TIMESTAMP,
            },
        )
        claimed = {
            "notificationId": job.get("notificationId"),
            "userId": job.get("userId"),
            "attempts": attempts,
            "claimToken": claim_token,
        }

    claim_transaction(transaction)
    return claimed, exhausted


def finish_outbox_job(
    job_ref: Any,
    status_value: str,
    *,
    claim_token: str,
    **fields: Any,
) -> bool:
    """Finish a job only while this worker still owns its claim."""
    db = get_firestore_client()
    transaction = db.transaction()

    @firestore.transactional
    def finish_transaction(tx):
        """Perform the finish transaction operation."""
        snapshot = job_ref.get(transaction=tx)
        if not snapshot.exists:
            return False
        job = snapshot.to_dict() or {}
        if (
            job.get("status") != OUTBOX_PROCESSING
            or job.get("claimToken") != claim_token
        ):
            return False

        tx.update(
            job_ref,
            {
                "status": status_value,
                "updatedAt": firestore.SERVER_TIMESTAMP,
                "claimedAt": None,
                "claimToken": None,
                **fields,
            },
        )
        return True

    return finish_transaction(transaction)


def _retry_or_fail_outbox_job(
    job_ref: Any,
    *,
    attempts: int,
    error_code: str,
    retryable: bool,
    now: datetime,
    claim_token: str,
) -> bool | None:
    """Perform the retry or fail outbox job operation."""
    exhausted = attempts >= settings.NOTIFICATION_OUTBOX_MAX_ATTEMPTS
    if retryable and not exhausted:
        exponent = min(attempts - 1, 30)
        delay = min(
            settings.NOTIFICATION_OUTBOX_BASE_BACKOFF_SECONDS * (2**exponent),
            settings.NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS,
        )
        finished = finish_outbox_job(
            job_ref,
            OUTBOX_PENDING,
            claim_token=claim_token,
            nextAttemptAt=now + timedelta(seconds=delay),
            lastErrorCode=error_code,
        )
        return True if finished else None

    finished = finish_outbox_job(
        job_ref,
        OUTBOX_FAILED,
        claim_token=claim_token,
        lastErrorCode=(
            "MAX_ATTEMPTS_EXCEEDED" if retryable and exhausted else error_code
        ),
    )
    return False if finished else None


def process_notification_outbox(
    batch_size: int | None = None,
) -> dict[str, int]:
    """Process one bounded batch of eligible push jobs."""
    if not settings.FCM_ENABLED:
        return {
            "processed": 0,
            "sent": 0,
            "suppressed": 0,
            "retried": 0,
            "failed": 0,
            "skipped": 1,
        }

    if batch_size is None:
        batch_size = settings.NOTIFICATION_OUTBOX_BATCH_SIZE
    if not 1 <= batch_size <= settings.NOTIFICATION_OUTBOX_BATCH_SIZE:
        raise ValueError(
            "Outbox batch size must be between 1 and the configured maximum."
        )

    now = datetime.now(timezone.utc)
    stale_before = now - timedelta(
        seconds=settings.NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS
    )
    db = get_firestore_client()
    outbox = db.collection(OUTBOX_COLLECTION)
    pending = list(
        outbox.where("status", "==", OUTBOX_PENDING)
        .where("nextAttemptAt", "<=", now)
        .order_by("nextAttemptAt")
        .limit(batch_size)
        .stream()
    )
    stale = list(
        outbox.where("status", "==", OUTBOX_PROCESSING)
        .where("claimedAt", "<=", stale_before)
        .order_by("claimedAt")
        .limit(batch_size)
        .stream()
    )

    jobs = []
    seen: set[str] = set()
    for snapshot in stale + pending:
        if snapshot.id in seen:
            continue
        seen.add(snapshot.id)
        jobs.append(snapshot)
        if len(jobs) >= batch_size:
            break

    result = {
        "processed": 0,
        "sent": 0,
        "suppressed": 0,
        "retried": 0,
        "failed": 0,
        "skipped": 0,
    }

    for candidate in jobs:
        result["processed"] += 1
        job_ref = candidate.reference
        claimed = None
        try:
            claimed, exhausted = claim_outbox_job(
                job_ref,
                now=now,
                stale_before=stale_before,
            )
            if exhausted:
                result["failed"] += 1
                continue
            if claimed is None:
                result["skipped"] += 1
                continue

            notification_id = claimed.get("notificationId")
            user_id = claimed.get("userId")
            if not notification_id or not user_id:
                finished = finish_outbox_job(
                    job_ref,
                    OUTBOX_FAILED,
                    claim_token=claimed["claimToken"],
                    lastErrorCode="INVALID_JOB",
                )
                result["failed" if finished else "skipped"] += 1
                continue

            notification_snapshot = (
                db.collection(NOTIFICATIONS_COLLECTION).document(notification_id).get()
            )
            if not notification_snapshot.exists:
                finished = finish_outbox_job(
                    job_ref,
                    OUTBOX_FAILED,
                    claim_token=claimed["claimToken"],
                    lastErrorCode="NOTIFICATION_MISSING",
                )
                result["failed" if finished else "skipped"] += 1
                continue

            notification = notification_snapshot.to_dict() or {}
            try:
                preferences = get_notification_preferences(user_id)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                logger.error(
                    "Notification outbox preference lookup failed (%s).",
                    type(exc).__name__,
                )
                retried = _retry_or_fail_outbox_job(
                    job_ref,
                    attempts=claimed["attempts"],
                    error_code="PREFERENCE_LOOKUP_FAILED",
                    retryable=True,
                    now=now,
                    claim_token=claimed["claimToken"],
                )
                if retried is None:
                    result["skipped"] += 1
                else:
                    result["retried" if retried else "failed"] += 1
                continue

            notification_type = notification.get("type")
            if not preferences.get("push_enabled", True) or not preferences.get(
                "enabled_types", {}
            ).get(
                notification_type,
                True,
            ):
                finished = finish_outbox_job(
                    job_ref,
                    OUTBOX_SUPPRESSED,
                    claim_token=claimed["claimToken"],
                    lastErrorCode=None,
                )
                result["suppressed" if finished else "skipped"] += 1
                continue

            try:
                send_push_notification(
                    user_id=user_id,
                    title=notification.get("title", ""),
                    body=notification.get("body", ""),
                    data=notification.get("data") or {},
                    notification_id=notification_id,
                    notification_type=notification_type,
                    raise_on_failure=True,
                )
            except PushDeliveryError as exc:
                retried = _retry_or_fail_outbox_job(
                    job_ref,
                    attempts=claimed["attempts"],
                    error_code=exc.code,
                    retryable=exc.retryable,
                    now=now,
                    claim_token=claimed["claimToken"],
                )
                if retried is None:
                    result["skipped"] += 1
                else:
                    result["retried" if retried else "failed"] += 1
                continue

            finished = finish_outbox_job(
                job_ref,
                OUTBOX_SENT,
                claim_token=claimed["claimToken"],
                sentAt=firestore.SERVER_TIMESTAMP,
                lastErrorCode=None,
            )
            result["sent" if finished else "skipped"] += 1
        except Exception as exc:  # pylint: disable=broad-exception-caught
            logger.error(
                "Notification outbox job processing failed (%s).",
                type(exc).__name__,
            )
            if claimed is not None:
                try:
                    retried = _retry_or_fail_outbox_job(
                        job_ref,
                        attempts=claimed.get("attempts", 1),
                        error_code="WORKER_ERROR",
                        retryable=True,
                        now=now,
                        claim_token=claimed["claimToken"],
                    )
                    if retried is None:
                        result["skipped"] += 1
                    else:
                        result["retried" if retried else "failed"] += 1
                except Exception as state_error:  # pylint: disable=broad-exception-caught
                    logger.error(
                        "Notification outbox job state could not be updated (%s).",
                        type(state_error).__name__,
                    )
                    result["failed"] += 1
            else:
                result["failed"] += 1

    return result


def _default_notification_preferences() -> dict[str, Any]:
    """Return enabled defaults for every notification type."""

    return {
        "push_enabled": True,
        "enabled_types": {
            notification_type.value: True for notification_type in NotificationType
        },
        "updated_at": None,
    }


def get_notification_preferences(user_id: str) -> dict[str, Any]:
    """Retrieve a user's notification preferences or return defaults."""

    db = get_firestore_client()
    snapshot = db.collection(PREFERENCES_COLLECTION).document(user_id).get()

    preferences = _default_notification_preferences()

    if not snapshot.exists:
        return preferences

    stored = snapshot.to_dict() or {}
    preferences["push_enabled"] = stored.get("pushEnabled", True)
    preferences["enabled_types"].update(stored.get("enabledTypes", {}))
    preferences["updated_at"] = stored.get("updatedAt")

    return preferences


def update_notification_preferences(
    user_id: str,
    updates: NotificationPreferencesUpdate,
) -> dict[str, Any]:
    """Update only the supplied notification preference fields."""

    db = get_firestore_client()
    document_ref = db.collection(PREFERENCES_COLLECTION).document(user_id)

    current = get_notification_preferences(user_id)
    update_data = updates.model_dump(
        mode="json",
        exclude_unset=True,
    )

    if "push_enabled" in update_data:
        current["push_enabled"] = update_data["push_enabled"]

    if "enabled_types" in update_data:
        current["enabled_types"].update(update_data["enabled_types"])

    document_ref.set(
        {
            "userId": user_id,
            "pushEnabled": current["push_enabled"],
            "enabledTypes": current["enabled_types"],
            "updatedAt": firestore.SERVER_TIMESTAMP,
        }
    )

    current["updated_at"] = None

    return current
