"""Provide notifications application functionality."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.device_tokens import DeviceTokenEncryptionError
from app.core.firestore_pagination import InvalidPaginationCursorError
from app.core.config import settings
from app.core.rate_limit import WRITE_POLICY, rate_limit_dependency
from app.core.security import get_active_campus_user, require_roles
from app.modules.auth.enums import UserRole
from app.modules.notifications.schemas import (
    DeviceDeleteResponse,
    DeviceListResponse,
    DeviceRegisterRequest,
    DeviceResponse,
    NotificationListResponse,
    NotificationMarkAllReadResponse,
    NotificationOutboxProcessResponse,
    NotificationResponse,
    NotificationUnreadCountResponse,
    NotificationPreferencesUpdate,
    NotificationPreferencesResponse,
)
from app.modules.notifications.service import (
    DeviceNotFoundError,
    NotificationNotFoundError,
    count_notifications,
    get_notification_preferences,
    get_unread_notification_count,
    list_notifications,
    list_user_devices,
    mark_all_notifications_as_read,
    mark_notification_as_read,
    register_device,
    remove_device,
    process_notification_outbox,
    update_notification_preferences,
)
from app.modules.notifications.fcm_provider import FCMDisabledError


router = APIRouter(
    prefix="/notifications",
    tags=["Notifications"],
)
logger = logging.getLogger(__name__)
write_rate_limit = rate_limit_dependency(
    WRITE_POLICY,
    get_active_campus_user,
)


def get_authenticated_uid(campus_user: dict) -> str:
    """Return the UID of the authenticated Firebase user."""

    return campus_user["firebase_user"]["uid"]


@router.post(
    "/admin/outbox/process",
    response_model=NotificationOutboxProcessResponse,
    dependencies=[Depends(write_rate_limit)],
)
def process_notification_outbox_batch(
    batch_size: int = Query(
        default=settings.NOTIFICATION_OUTBOX_BATCH_SIZE,
        ge=1,
        le=settings.NOTIFICATION_OUTBOX_BATCH_SIZE,
    ),
    _: dict = Depends(require_roles(UserRole.ADMIN)),
):
    """Process notification outbox batch."""
    if not settings.FCM_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "FCM_DISABLED",
                "message": "Push delivery is disabled.",
            },
        )
    try:
        return process_notification_outbox(batch_size)
    except Exception as exc:
        logger.error(
            "Notification outbox batch could not be processed (%s).",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "NOTIFICATION_OUTBOX_UNAVAILABLE",
                "message": "Notification delivery processing is temporarily unavailable.",
            },
        ) from exc


@router.get(
    "",
    response_model=NotificationListResponse,
)
def get_my_notifications(
    limit: int = Query(default=20, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return my notifications."""
    user_id = get_authenticated_uid(campus_user)

    try:
        options = {"user_id": user_id, "limit": limit}
        if start_after is not None:
            options["start_after"] = start_after
        notifications = list_notifications(**options)
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc

    unread_count = get_unread_notification_count(user_id)
    total = count_notifications(user_id)

    return {
        "items": notifications,
        "unread_count": unread_count,
        "total": total,
    }


@router.get(
    "/unread-count",
    response_model=NotificationUnreadCountResponse,
)
def get_my_unread_notification_count(
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return my unread notification count."""
    user_id = get_authenticated_uid(campus_user)

    return {
        "unread_count": get_unread_notification_count(user_id),
    }


@router.patch(
    "/read-all",
    response_model=NotificationMarkAllReadResponse,
    dependencies=[Depends(write_rate_limit)],
)
def mark_all_my_notifications_as_read(
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the mark all my notifications as read operation."""
    user_id = get_authenticated_uid(campus_user)

    updated_count = mark_all_notifications_as_read(user_id)

    return {
        "updated_count": updated_count,
    }


@router.patch(
    "/{notification_id}/read",
    response_model=NotificationResponse,
    dependencies=[Depends(write_rate_limit)],
)
def mark_my_notification_as_read(
    notification_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the mark my notification as read operation."""
    user_id = get_authenticated_uid(campus_user)

    try:
        return mark_notification_as_read(
            user_id=user_id,
            notification_id=notification_id,
        )
    except NotificationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "NOTIFICATION_NOT_FOUND",
                "message": "Notification does not exist.",
            },
        ) from exc


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(write_rate_limit)],
)
def register_my_device(
    device_data: DeviceRegisterRequest,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the register my device operation."""
    user_id = get_authenticated_uid(campus_user)

    try:
        return register_device(
            user_id=user_id,
            device_data=device_data,
        )
    except FCMDisabledError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "FCM_DISABLED",
                "message": "Push device registration is disabled.",
            },
        ) from exc
    except DeviceTokenEncryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "DEVICE_TOKEN_STORAGE_UNAVAILABLE",
                "message": "Device token encryption is not configured.",
            },
        ) from exc
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DEVICE_TOKEN_ALREADY_REGISTERED",
                "message": "This device token is already registered.",
            },
        ) from None


@router.get(
    "/devices",
    response_model=DeviceListResponse,
)
def get_my_devices(
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return my devices."""
    user_id = get_authenticated_uid(campus_user)
    try:
        if limit == 50 and start_after is None:
            devices = list_user_devices(user_id)
        else:
            devices = list_user_devices(user_id, limit, start_after)
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc

    return {
        "items": devices,
        "total": len(devices),
    }


@router.delete(
    "/devices/{device_id}",
    response_model=DeviceDeleteResponse,
    dependencies=[Depends(write_rate_limit)],
)
def delete_my_device(
    device_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Delete my device."""
    user_id = get_authenticated_uid(campus_user)

    try:
        remove_device(
            user_id=user_id,
            device_id=device_id,
        )
    except DeviceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "DEVICE_NOT_FOUND",
                "message": "Device does not exist.",
            },
        ) from exc

    return {"message": "Device removed successfully."}


@router.get(
    "/preferences",
    response_model=NotificationPreferencesResponse,
)
def get_my_notification_preferences(
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return my notification preferences."""
    user_id = get_authenticated_uid(campus_user)

    return get_notification_preferences(user_id)


@router.patch(
    "/preferences",
    response_model=NotificationPreferencesResponse,
    dependencies=[Depends(write_rate_limit)],
)
def update_my_notification_preferences(
    updates: NotificationPreferencesUpdate,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Update my notification preferences."""
    user_id = get_authenticated_uid(campus_user)

    return update_notification_preferences(
        user_id=user_id,
        updates=updates,
    )
