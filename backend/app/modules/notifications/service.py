"""Notification persistence and retrieval using Firestore."""

import hashlib
import logging
from typing import Any

from firebase_admin import firestore, messaging
from firebase_admin.exceptions import FirebaseError
from google.api_core.exceptions import AlreadyExists

from app.core.firebase import get_firebase_app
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


class NotificationNotFoundError(Exception):
    """Raised when a notification does not exist or is not owned by a user."""


def _notification_document_id(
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
    """Create a notification and report whether it was newly created."""

    db = get_firestore_client()

    notification_id = _notification_document_id(
        notification_data.user_id,
        notification_data.event_key,
    )

    notification_ref = (
        db.collection(NOTIFICATIONS_COLLECTION)
        .document(notification_id)
    )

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

    created = False

    try:
        notification_ref.create(document_data)
        created = True
    except AlreadyExists:
        pass

    snapshot = notification_ref.get()

    if not snapshot.exists:
        raise RuntimeError(
            "Notification creation could not be verified."
        )

    notification = serialize_notification(
        snapshot.id,
        snapshot.to_dict(),
    )

    return notification, created


def create_notification(
    notification_data: NotificationCreate,
) -> dict[str, Any]:
    """Create an in-app notification once per user and event key."""

    notification, _ = create_notification_with_status(
        notification_data
    )
    return notification


def create_notification_safely(
    notification_data: NotificationCreate,
) -> dict[str, Any] | None:
    """
    Create an in-app notification and send push only for a new event.

    Notification failures must never interrupt queue operations.
    """

    try:
        notification, created = create_notification_with_status(
            notification_data
        )
    except Exception:
        logger.exception(
            "Queue event notification could not be delivered."
        )
        return None

    if not created:
        return notification

    try:
        preferences = get_notification_preferences(
            notification_data.user_id
        )
    except Exception:
        # Fail closed: preference lookup failures must not bypass a
        # possible explicit push/type opt-out.
        logger.exception(
            "Could not read notification preferences; push delivery suppressed."
        )
        return notification

    if not preferences["push_enabled"]:
        return notification

    if not preferences["enabled_types"].get(
        notification_data.type.value,
        True,
    ):
        return notification

    try:
        send_push_notification(
            user_id=notification_data.user_id,
            title=notification_data.title,
            body=notification_data.body,
            data=notification_data.data,
            notification_id=notification.get("id"),
            notification_type=notification_data.type.value,
        )
    except Exception:
        # FCM delivery is best-effort and must not affect the in-app record.
        logger.exception(
            "Push delivery could not be completed."
        )

    return notification



def list_notifications(
    user_id: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """List the newest notifications belonging to one user."""

    if not 1 <= limit <= 100:
        raise ValueError("Notification limit must be between 1 and 100.")

    db = get_firestore_client()

    snapshots = (
        db.collection(NOTIFICATIONS_COLLECTION)
        .where("userId", "==", user_id)
        .order_by(
            "createdAt",
            direction=firestore.Query.DESCENDING,
        )
        .limit(limit)
        .stream()
    )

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
        db.collection(NOTIFICATIONS_COLLECTION)
        .where("userId", "==", user_id)
        .count()
    )

    result = aggregation.get()
    return int(result[0][0].value)


def get_unread_notification_count(user_id: str) -> int:
    """Count unread notifications belonging to one user."""

    db = get_firestore_client()

    snapshots = (
        db.collection(NOTIFICATIONS_COLLECTION)
        .where("userId", "==", user_id)
        .where("isRead", "==", False)
        .stream()
    )

    return sum(1 for _ in snapshots)


def mark_notification_as_read(
    user_id: str,
    notification_id: str,
) -> dict[str, Any]:
    """Mark a notification as read after verifying ownership."""

    db = get_firestore_client()

    notification_ref = (
        db.collection(NOTIFICATIONS_COLLECTION)
        .document(notification_id)
    )

    snapshot = notification_ref.get()

    if (
        not snapshot.exists
        or snapshot.to_dict().get("userId") != user_id
    ):
        raise NotificationNotFoundError(
            "Notification does not exist."
        )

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


def _device_document_id(token: str) -> str:
    """Generate a deterministic document ID from an FCM token."""

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def serialize_device(device_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Serialize a device without exposing its FCM token."""

    return {
        "device_id": device_id,
        "platform": data["platform"],
        "is_active": data.get("isActive", True),
    }


def _reactivate_device(device_ref: Any, platform: str) -> None:
    """Update a device atomically and reactivate it."""

    device_ref.update(
        {
            "platform": platform,
            "isActive": True,
            "updatedAt": firestore.SERVER_TIMESTAMP,
            "lastSeenAt": firestore.SERVER_TIMESTAMP,
        }
    )


def register_device(
    user_id: str,
    device_data: DeviceRegisterRequest,
) -> dict[str, Any]:
    """Register or update an FCM device token."""

    db = get_firestore_client()

    device_id = _device_document_id(device_data.token)

    device_ref = (
        db.collection(DEVICES_COLLECTION)
        .document(device_id)
    )

    existing = device_ref.get()

    if existing.exists:
        existing_data = existing.to_dict()

        if existing_data.get("userId") != user_id:
            raise ValueError("This device token is already registered.")
        _reactivate_device(device_ref, device_data.platform.value)
    else:
        try:
            device_ref.create(
                {
                    "userId": user_id,
                    "token": device_data.token,
                    "platform": device_data.platform.value,
                    "isActive": True,
                    "createdAt": firestore.SERVER_TIMESTAMP,
                    "updatedAt": firestore.SERVER_TIMESTAMP,
                    "lastSeenAt": firestore.SERVER_TIMESTAMP,
                }
            )
        except AlreadyExists:
            # The deterministic document was created concurrently.
            conflicting = device_ref.get()
            if (
                not conflicting.exists
                or conflicting.to_dict().get("userId") != user_id
            ):
                raise ValueError(
                    "This device token is already registered."
                )
            _reactivate_device(
                device_ref,
                device_data.platform.value,
            )

    snapshot = device_ref.get()

    if not snapshot.exists:
        raise RuntimeError("Device registration could not be verified.")

    return serialize_device(snapshot.id, snapshot.to_dict())


def list_user_devices(user_id: str) -> list[dict[str, Any]]:
    """List active and inactive devices belonging to a user."""

    db = get_firestore_client()

    snapshots = (
        db.collection(DEVICES_COLLECTION)
        .where("userId", "==", user_id)
        .stream()
    )

    return [
        serialize_device(snapshot.id, snapshot.to_dict())
        for snapshot in snapshots
    ]


def remove_device(user_id: str, device_id: str) -> None:
    """Remove a device only after verifying its ownership."""

    db = get_firestore_client()

    device_ref = (
        db.collection(DEVICES_COLLECTION)
        .document(device_id)
    )

    snapshot = device_ref.get()

    if (
        not snapshot.exists
        or snapshot.to_dict().get("userId") != user_id
    ):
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
    except Exception:
        logger.exception(
            "Failed to deactivate invalid FCM device: %s",
            device_id,
        )
        return False


def _delivery_document_id(
    notification_id: str,
    device_id: str,
) -> str:
    """Generate a stable ID for a notification/device delivery record."""

    value = f"{notification_id}:{device_id}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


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
            .document(
                _delivery_document_id(notification_id, device_id)
            )
            .set(delivery_data, merge=True)
        )
    except Exception:
        logger.exception(
            "Could not persist notification delivery status for device: %s",
            device_id,
        )


def send_push_notification(
    user_id: str,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    notification_id: str | None = None,
    notification_type: str | None = None,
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

    try:
        db = get_firestore_client()
        devices = (
            db.collection(DEVICES_COLLECTION)
            .where("userId", "==", user_id)
            .where("isActive", "==", True)
            .stream()
        )
    except Exception:
        logger.exception(
            "Could not retrieve active FCM devices for user."
        )
        return result

    firebase_app = None

    for device in devices:
        device_data = device.to_dict() or {}
        token = device_data.get("token")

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
                "Deactivated invalid FCM device: %s",
                device.id,
            )

        except FirebaseError:
            result["failed"] += 1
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
            logger.exception(
                "FCM delivery failed for device: %s",
                device.id,
            )

        except Exception:
            result["failed"] += 1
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
            logger.exception(
                "Unexpected FCM delivery failure for device: %s",
                device.id,
            )

    return result


def _default_notification_preferences() -> dict[str, Any]:
    """Return enabled defaults for every notification type."""

    return {
        "push_enabled": True,
        "enabled_types": {
            notification_type.value: True
            for notification_type in NotificationType
        },
        "updated_at": None,
    }


def get_notification_preferences(user_id: str) -> dict[str, Any]:
    """Retrieve a user's notification preferences or return defaults."""

    db = get_firestore_client()
    snapshot = (
        db.collection(PREFERENCES_COLLECTION)
        .document(user_id)
        .get()
    )

    preferences = _default_notification_preferences()

    if not snapshot.exists:
        return preferences

    stored = snapshot.to_dict() or {}
    preferences["push_enabled"] = stored.get("pushEnabled", True)
    preferences["enabled_types"].update(
        stored.get("enabledTypes", {})
    )
    preferences["updated_at"] = stored.get("updatedAt")

    return preferences


def update_notification_preferences(
    user_id: str,
    updates: NotificationPreferencesUpdate,
) -> dict[str, Any]:
    """Update only the supplied notification preference fields."""

    db = get_firestore_client()
    document_ref = (
        db.collection(PREFERENCES_COLLECTION)
        .document(user_id)
    )

    current = get_notification_preferences(user_id)
    update_data = updates.model_dump(
        mode="json",
        exclude_unset=True,
    )

    if "push_enabled" in update_data:
        current["push_enabled"] = update_data["push_enabled"]

    if "enabled_types" in update_data:
        current["enabled_types"].update(
            update_data["enabled_types"]
        )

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
