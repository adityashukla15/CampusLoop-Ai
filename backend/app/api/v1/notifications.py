from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.security import get_active_campus_user
from app.modules.notifications.schemas import (
    DeviceDeleteResponse,
    DeviceListResponse,
    DeviceRegisterRequest,
    DeviceResponse,
    NotificationListResponse,
    NotificationMarkAllReadResponse,
    NotificationResponse,
    NotificationUnreadCountResponse,
    NotificationPreferencesUpdate,
    NotificationPreferencesResponse,
)
from app.modules.notifications.service import (
    DeviceNotFoundError,
    NotificationNotFoundError,
    count_notifications,
    get_unread_notification_count,
    get_notification_preferences,
    update_notification_preferences,
    list_notifications,
    list_user_devices,
    mark_all_notifications_as_read,
    mark_notification_as_read,
    register_device,
    remove_device,
)


router = APIRouter(
    prefix="/notifications",
    tags=["Notifications"],
)


def get_authenticated_uid(campus_user: dict) -> str:
    """Return the UID of the authenticated Firebase user."""

    return campus_user["firebase_user"]["uid"]


@router.get(
    "",
    response_model=NotificationListResponse,
)
def get_my_notifications(
    limit: int = Query(default=20, ge=1, le=100),
    campus_user: dict = Depends(get_active_campus_user),
):
    user_id = get_authenticated_uid(campus_user)

    notifications = list_notifications(
        user_id=user_id,
        limit=limit,
    )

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
    user_id = get_authenticated_uid(campus_user)

    return {
        "unread_count": get_unread_notification_count(user_id),
    }


@router.patch(
    "/read-all",
    response_model=NotificationMarkAllReadResponse,
)
def mark_all_my_notifications_as_read(
    campus_user: dict = Depends(get_active_campus_user),
):
    user_id = get_authenticated_uid(campus_user)

    updated_count = mark_all_notifications_as_read(user_id)

    return {
        "updated_count": updated_count,
    }


@router.patch(
    "/{notification_id}/read",
    response_model=NotificationResponse,
)
def mark_my_notification_as_read(
    notification_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    user_id = get_authenticated_uid(campus_user)

    try:
        return mark_notification_as_read(
            user_id=user_id,
            notification_id=notification_id,
        )
    except NotificationNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "NOTIFICATION_NOT_FOUND",
                "message": "Notification does not exist.",
            },
        )


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_my_device(
    device_data: DeviceRegisterRequest,
    campus_user: dict = Depends(get_active_campus_user),
):
    user_id = get_authenticated_uid(campus_user)

    try:
        return register_device(
            user_id=user_id,
            device_data=device_data,
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DEVICE_TOKEN_ALREADY_REGISTERED",
                "message": "This device token is already registered.",
            },
        )


@router.get(
    "/devices",
    response_model=DeviceListResponse,
)
def get_my_devices(
    campus_user: dict = Depends(get_active_campus_user),
):
    user_id = get_authenticated_uid(campus_user)
    devices = list_user_devices(user_id)

    return {
        "items": devices,
        "total": len(devices),
    }


@router.delete(
    "/devices/{device_id}",
    response_model=DeviceDeleteResponse,
)
def delete_my_device(
    device_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    user_id = get_authenticated_uid(campus_user)

    try:
        remove_device(
            user_id=user_id,
            device_id=device_id,
        )
    except DeviceNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "DEVICE_NOT_FOUND",
                "message": "Device does not exist.",
            },
        )

    return {"message": "Device removed successfully."}


@router.get(
    "/preferences",
    response_model=NotificationPreferencesResponse,
)
def get_my_notification_preferences(
    campus_user: dict = Depends(get_active_campus_user),
):
    user_id = get_authenticated_uid(campus_user)

    return get_notification_preferences(user_id)


@router.patch(
    "/preferences",
    response_model=NotificationPreferencesResponse,
)
def update_my_notification_preferences(
    updates: NotificationPreferencesUpdate,
    campus_user: dict = Depends(get_active_campus_user),
):
    user_id = get_authenticated_uid(campus_user)

    return update_notification_preferences(
        user_id=user_id,
        updates=updates,
    )
