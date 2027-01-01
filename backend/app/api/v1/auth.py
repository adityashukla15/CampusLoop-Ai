"""Provide auth application functionality."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.firestore_pagination import InvalidPaginationCursorError
from app.core.security import (
    get_current_user,
    get_active_campus_user,
    require_roles,
)
from app.core.rate_limit import (
    AUTH_POLICY,
    WRITE_POLICY,
    rate_limit_dependency,
)
from app.modules.auth.enums import UserStatus
from app.modules.auth.schemas import (
    AdminUserResponse,
    AdminUserUpdate,
    UserProfileResponse,
    UserProfileUpdate,
)
from app.modules.auth.service import (
    AdminSelfRoleChangeError,
    AdminTargetNotFoundError,
    get_admin_user,
    list_admin_users,
    sync_user_profile,
    update_admin_user,
    update_user_profile,
)
from app.modules.auth.enums import UserRole
from app.modules.campuses.service import (
    get_campus,
    CampusInactiveError,
    CampusNotFoundError,
    UserNotFoundError,
    assign_user_to_campus,
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)

admin_router = APIRouter(
    prefix="/admin",
    tags=["Administration"],
)
user_write_rate_limit = rate_limit_dependency(
    WRITE_POLICY,
    get_active_campus_user,
)


def serialize_admin_user(profile: dict[str, Any]) -> dict[str, Any]:
    """Perform the serialize admin user operation."""
    campus_id = profile.get("campusId")
    campus = get_campus(campus_id) if campus_id else None

    return {
        "uid": profile["uid"],
        "email": profile.get("email"),
        "display_name": profile.get("displayName"),
        "role": profile.get("role", "STUDENT"),
        "status": profile.get("status", "ACTIVE"),
        "campus_id": campus_id,
        "campus_name": campus["name"] if campus else None,
        "department": profile.get("department"),
        "year": profile.get("year"),
        "created_at": profile["createdAt"],
        "updated_at": profile["updatedAt"],
    }


def serialize_user(current_user: dict[str, Any]) -> dict[str, Any]:
    """Perform the serialize user operation."""
    return {
        "uid": current_user.get("uid"),
        "email": current_user.get("email"),
        "email_verified": current_user.get("email_verified", False),
        "authenticated": True,
    }


def serialize_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Perform the serialize profile operation."""
    return {
        "uid": profile.get("uid"),
        "email": profile.get("email"),
        "display_name": profile.get("displayName"),
        "photo_url": profile.get("photoURL"),
        "role": profile.get("role"),
        "status": profile.get("status"),
        "email_verified": profile.get("emailVerified", False),
        "department": profile.get("department"),
        "year": profile.get("year"),
        "campus_id": profile.get("campusId"),
        "campus_name": (get_campus(profile.get("campusId")) or {}).get("name")
        if profile.get("campusId")
        else None,
        "campus_is_active": (get_campus(profile.get("campusId")) or {}).get("is_active")
        if profile.get("campusId")
        else None,
        "created_at": profile.get("createdAt"),
        "updated_at": profile.get("updatedAt"),
    }


def ensure_active_profile(profile: dict[str, Any]) -> None:
    """Ensure active profile."""
    if profile.get("status") != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "ACCOUNT_SUSPENDED",
                "message": "Your CampusLoop account is not active.",
            },
        )


@admin_router.get("/users", response_model=list[AdminUserResponse])
def list_users(
    limit: int = Query(default=50, ge=1, le=100),
    role: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    unassigned: bool = False,
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict[str, Any] = Depends(require_roles(UserRole.ADMIN)),
):
    """List users."""
    del campus_user
    try:
        profiles = list_admin_users(
            limit=limit,
            role=role,
            status=status_filter,
            search=search,
            unassigned=unassigned,
            start_after=start_after,
        )
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc
    return [serialize_admin_user(profile) for profile in profiles]


@admin_router.get("/users/{uid}", response_model=AdminUserResponse)
def get_admin_target(
    uid: str,
    campus_user: dict[str, Any] = Depends(require_roles(UserRole.ADMIN)),
):
    """Return admin target."""
    del campus_user
    profile = get_admin_user(uid)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "USER_NOT_FOUND", "message": "User does not exist."},
        )
    return serialize_admin_user(profile)


@admin_router.patch(
    "/users/{uid}",
    response_model=AdminUserResponse,
    dependencies=[Depends(user_write_rate_limit)],
)
def update_admin_target(
    uid: str,
    update: AdminUserUpdate,
    campus_user: dict[str, Any] = Depends(require_roles(UserRole.ADMIN)),
):
    """Update admin target."""
    actor_uid = campus_user["firebase_user"]["uid"]
    updates = update.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "EMPTY_ADMIN_UPDATE",
                "message": "Provide at least one field to update.",
            },
        )

    campus_id = updates.pop("campus_id", None)

    if campus_id:
        try:
            assign_user_to_campus(campus_id=campus_id, uid=uid, actor_uid=actor_uid)
        except CampusNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "CAMPUS_NOT_FOUND",
                    "message": "Campus does not exist.",
                },
            ) from exc
        except UserNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail={"code": "USER_NOT_FOUND", "message": "User does not exist."},
            ) from exc
        except CampusInactiveError as exc:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "CAMPUS_INACTIVE",
                    "message": "Cannot assign a user to an inactive campus.",
                },
            ) from exc

    try:
        profile = update_admin_user(
            target_uid=uid,
            actor_uid=actor_uid,
            updates=updates,
        )
    except AdminTargetNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "USER_NOT_FOUND", "message": "User does not exist."},
        ) from exc
    except AdminSelfRoleChangeError as exc:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "SELF_ROLE_CHANGE",
                "message": "Administrators cannot change their own role.",
            },
        ) from exc

    return serialize_admin_user(profile)


@router.get("/me")
async def get_my_profile(
    current_user: dict[str, Any] = Depends(get_current_user),
):
    """Return my profile."""
    return serialize_user(current_user)


@router.post(
    "/verify",
    dependencies=[Depends(rate_limit_dependency(AUTH_POLICY))],
)
async def verify_authentication(
    current_user: dict[str, Any] = Depends(get_current_user),
):
    """Perform the verify authentication operation."""
    return {
        "message": "Authentication successful.",
        **serialize_user(current_user),
    }


@router.post(
    "/profile/sync",
    response_model=UserProfileResponse,
    dependencies=[Depends(rate_limit_dependency(AUTH_POLICY))],
)
async def sync_profile(
    current_user: dict[str, Any] = Depends(get_current_user),
):
    """Synchronize profile."""
    profile = sync_user_profile(current_user)

    ensure_active_profile(profile)

    return serialize_profile(profile)


@router.get(
    "/profile",
    response_model=UserProfileResponse,
)
async def get_profile(
    campus_user: dict[str, Any] = Depends(get_active_campus_user),
):
    """Return profile."""
    profile = campus_user["profile"]

    return serialize_profile(profile)


@router.put(
    "/profile",
    response_model=UserProfileResponse,
    dependencies=[Depends(user_write_rate_limit)],
)
async def update_profile(
    profile_data: UserProfileUpdate,
    campus_user: dict[str, Any] = Depends(get_active_campus_user),
):
    """Update profile."""
    current_user = campus_user["firebase_user"]

    updates = profile_data.model_dump(exclude_unset=True)

    field_mapping = {
        "display_name": "displayName",
        "photo_url": "photoURL",
        "department": "department",
        "year": "year",
    }

    firestore_updates = {
        field_mapping[field]: value for field, value in updates.items()
    }

    if not firestore_updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "EMPTY_PROFILE_UPDATE",
                "message": "Provide at least one profile field to update.",
            },
        )

    updated_profile = update_user_profile(
        current_user["uid"],
        firestore_updates,
    )

    if updated_profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PROFILE_NOT_FOUND",
                "message": "User profile does not exist.",
            },
        )

    return serialize_profile(updated_profile)
