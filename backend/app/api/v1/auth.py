from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import (
    get_current_user,
    get_active_campus_user,
)
from app.modules.auth.enums import UserStatus
from app.modules.auth.schemas import (
    UserProfileResponse,
    UserProfileUpdate,
)
from app.modules.auth.service import (
    sync_user_profile,
    update_user_profile,
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


def serialize_user(current_user: dict[str, Any]) -> dict[str, Any]:
    return {
        "uid": current_user.get("uid"),
        "email": current_user.get("email"),
        "email_verified": current_user.get("email_verified", False),
        "authenticated": True,
    }


def serialize_profile(profile: dict[str, Any]) -> dict[str, Any]:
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
        "created_at": profile.get("createdAt"),
        "updated_at": profile.get("updatedAt"),
    }


def ensure_active_profile(profile: dict[str, Any]) -> None:
    if profile.get("status") != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "ACCOUNT_SUSPENDED",
                "message": "Your CampusLoop account is not active.",
            },
        )


@router.get("/me")
async def get_my_profile(
    current_user: dict[str, Any] = Depends(get_current_user),
):
    return serialize_user(current_user)


@router.post("/verify")
async def verify_authentication(
    current_user: dict[str, Any] = Depends(get_current_user),
):
    return {
        "message": "Authentication successful.",
        **serialize_user(current_user),
    }


@router.post(
    "/profile/sync",
    response_model=UserProfileResponse,
)
async def sync_profile(
    current_user: dict[str, Any] = Depends(get_current_user),
):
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
    profile = campus_user["profile"]

    return serialize_profile(profile)


@router.put(
    "/profile",
    response_model=UserProfileResponse,
)
async def update_profile(
    profile_data: UserProfileUpdate,
    campus_user: dict[str, Any] = Depends(get_active_campus_user),
):
    current_user = campus_user["firebase_user"]

    updates = profile_data.model_dump(exclude_unset=True)

    field_mapping = {
        "display_name": "displayName",
        "photo_url": "photoURL",
        "department": "department",
        "year": "year",
    }

    firestore_updates = {
        field_mapping[field]: value
        for field, value in updates.items()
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
