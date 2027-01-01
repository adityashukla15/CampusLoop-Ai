"""Provide announcements application functionality."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.firestore_pagination import InvalidPaginationCursorError
from app.core.rate_limit import WRITE_POLICY, rate_limit_dependency
from app.core.security import get_active_campus_user, require_roles
from app.modules.auth.enums import UserRole
from app.modules.announcements.enums import AudienceRole, AnnouncementStatus
from app.modules.announcements.schemas import (
    AnnouncementCreate,
    AnnouncementResponse,
    AnnouncementUpdate,
)
from app.modules.announcements.service import (
    AnnouncementCampusMismatchError,
    AnnouncementCampusRequiredError,
    AnnouncementNotFoundError,
    AnnouncementPermissionError,
    AnnouncementStateError,
    archive_announcement,
    create_announcement,
    get_announcement,
    list_announcements,
    publish_announcement,
    update_announcement,
)


router = APIRouter(
    prefix="/announcements",
    tags=["Announcements"],
)
write_rate_limit = rate_limit_dependency(
    WRITE_POLICY,
    get_active_campus_user,
)

MANAGER_DEPENDENCY = require_roles(
    UserRole.ADMIN,
    UserRole.FACULTY,
    UserRole.STAFF,
)


def get_campus_id(campus_user: dict) -> str:
    """Return campus id."""
    campus_id = campus_user["profile"].get("campusId")
    if not campus_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CAMPUS_NOT_ASSIGNED",
                "message": "Campus is not assigned to this profile.",
            },
        )
    return campus_id


def get_uid(campus_user: dict) -> str:
    """Return uid."""
    return campus_user["firebase_user"]["uid"]


def get_role(campus_user: dict) -> str:
    """Return role."""
    return campus_user["profile"].get("role")


def map_announcement_error(exc: Exception):
    """Perform the map announcement error operation."""
    if isinstance(exc, AnnouncementNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "ANNOUNCEMENT_NOT_FOUND",
                "message": str(exc),
            },
        )

    if isinstance(exc, AnnouncementCampusMismatchError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "ANNOUNCEMENT_NOT_FOUND",
                "message": "Announcement does not exist.",
            },
        )

    if isinstance(exc, AnnouncementPermissionError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "ANNOUNCEMENT_NOT_OWNED",
                "message": str(exc),
            },
        )

    if isinstance(exc, AnnouncementCampusRequiredError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CAMPUS_NOT_ASSIGNED",
                "message": str(exc),
            },
        )

    if isinstance(exc, AnnouncementStateError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ANNOUNCEMENT_INVALID_STATE",
                "message": str(exc),
            },
        )

    raise exc


@router.post(
    "",
    response_model=AnnouncementResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(write_rate_limit)],
)
def create_new_announcement(
    payload: AnnouncementCreate,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Create new announcement."""
    try:
        return create_announcement(
            campus_user,
            payload.model_dump(),
        )
    except (
        AnnouncementPermissionError,
        AnnouncementCampusRequiredError,
    ) as exc:
        map_announcement_error(exc)


@router.get(
    "",
    response_model=list[AnnouncementResponse],
)
def get_campus_announcements(
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return campus announcements."""
    campus_id = get_campus_id(campus_user)
    role = get_role(campus_user)

    # ADMIN has campus-wide visibility; audience targeting applies to
    # STUDENT, FACULTY, and STAFF feeds only.
    audience_role = None if role == UserRole.ADMIN.value else role

    if (
        audience_role not in {item.value for item in AudienceRole}
        and audience_role is not None
    ):
        return []

    try:
        options = {
            "campus_id": campus_id,
            "audience_role": audience_role,
            "limit": limit,
        }
        if start_after is not None:
            options["start_after"] = start_after
        return list_announcements(**options)
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc


@router.get(
    "/{announcement_id}",
    response_model=AnnouncementResponse,
)
def retrieve_announcement(
    announcement_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Perform the retrieve announcement operation."""
    campus_id = get_campus_id(campus_user)
    uid = get_uid(campus_user)
    role = get_role(campus_user)

    try:
        announcement = get_announcement(
            announcement_id,
            campus_id,
        )
    except (
        AnnouncementNotFoundError,
        AnnouncementCampusMismatchError,
    ) as exc:
        map_announcement_error(exc)

    is_admin = role == UserRole.ADMIN.value
    is_manager = role in {
        UserRole.ADMIN.value,
        UserRole.FACULTY.value,
        UserRole.STAFF.value,
    }

    if announcement["status"] == AnnouncementStatus.PUBLISHED.value:
        expires_at = announcement.get("expires_at")
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= datetime.now(timezone.utc):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={
                        "code": "ANNOUNCEMENT_NOT_FOUND",
                        "message": "Announcement does not exist.",
                    },
                )

        if role not in announcement["target_roles"] and not is_admin:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "ANNOUNCEMENT_NOT_FOUND",
                    "message": "Announcement does not exist.",
                },
            )
        return announcement

    can_view_unpublished = is_manager and (
        is_admin or announcement["created_by"] == uid
    )

    if not can_view_unpublished:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "ANNOUNCEMENT_NOT_FOUND",
                "message": "Announcement does not exist.",
            },
        )

    return announcement


@router.patch(
    "/{announcement_id}",
    response_model=AnnouncementResponse,
    dependencies=[Depends(write_rate_limit)],
)
def update_existing_announcement(
    announcement_id: str,
    payload: AnnouncementUpdate,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Update existing announcement."""
    try:
        return update_announcement(
            announcement_id,
            campus_user,
            payload.model_dump(exclude_unset=True),
        )
    except (
        AnnouncementNotFoundError,
        AnnouncementCampusMismatchError,
        AnnouncementPermissionError,
        AnnouncementStateError,
        AnnouncementCampusRequiredError,
    ) as exc:
        map_announcement_error(exc)


@router.post(
    "/{announcement_id}/publish",
    response_model=AnnouncementResponse,
    dependencies=[Depends(write_rate_limit)],
)
def publish_existing_announcement(
    announcement_id: str,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Perform the publish existing announcement operation."""
    try:
        return publish_announcement(
            announcement_id,
            campus_user,
        )
    except (
        AnnouncementNotFoundError,
        AnnouncementCampusMismatchError,
        AnnouncementPermissionError,
        AnnouncementStateError,
        AnnouncementCampusRequiredError,
    ) as exc:
        map_announcement_error(exc)


@router.post(
    "/{announcement_id}/archive",
    response_model=AnnouncementResponse,
    dependencies=[Depends(write_rate_limit)],
)
def archive_existing_announcement(
    announcement_id: str,
    campus_user: dict = Depends(MANAGER_DEPENDENCY),
):
    """Perform the archive existing announcement operation."""
    try:
        return archive_announcement(
            announcement_id,
            campus_user,
        )
    except (
        AnnouncementNotFoundError,
        AnnouncementCampusMismatchError,
        AnnouncementPermissionError,
        AnnouncementStateError,
        AnnouncementCampusRequiredError,
    ) as exc:
        map_announcement_error(exc)
