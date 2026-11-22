from typing import Any

from fastapi import APIRouter, Depends

from app.core.security import get_current_user


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


@router.get("/me")
async def get_my_profile(
    current_user: dict[str, Any] = Depends(get_current_user),
):
    """
    Return the authenticated Firebase user's basic profile.
    """

    return {
        "authenticated": True,
        "uid": current_user.get("uid"),
        "email": current_user.get("email"),
        "email_verified": current_user.get("email_verified", False),
        "name": current_user.get("name"),
        "picture": current_user.get("picture"),
    }