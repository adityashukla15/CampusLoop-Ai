"""Provide campuses application functionality."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.firestore_pagination import InvalidPaginationCursorError
from app.core.rate_limit import WRITE_POLICY, rate_limit_dependency
from app.core.security import get_active_campus_user, require_roles
from app.modules.auth.enums import UserRole
from app.modules.campuses.schemas import (
    CampusCreate,
    CampusResponse,
    CampusUpdate,
)
from app.modules.campuses.service import (
    CampusCodeAlreadyExistsError,
    CampusInactiveError,
    CampusNotFoundError,
    UserNotFoundError,
    assign_user_to_campus,
    create_campus,
    get_campus,
    list_campuses,
    update_campus,
)


router = APIRouter(
    prefix="/campuses",
    tags=["Campus Management"],
)
write_rate_limit = rate_limit_dependency(
    WRITE_POLICY,
    get_active_campus_user,
)


@router.post(
    "",
    response_model=CampusResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(write_rate_limit)],
)
def create_new_campus(
    campus_data: CampusCreate,
    _campus_user: dict = Depends(require_roles(UserRole.ADMIN)),
):
    """Create new campus."""
    try:
        return create_campus(campus_data.model_dump())
    except CampusCodeAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CAMPUS_CODE_ALREADY_EXISTS",
                "message": "A campus with this code already exists.",
            },
        ) from exc


@router.get(
    "",
    response_model=list[CampusResponse],
)
def get_all_campuses(
    active_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return all campuses."""
    is_admin = campus_user["profile"].get("role") == UserRole.ADMIN.value

    try:
        options = {
            "active_only": True if not is_admin else active_only,
            "limit": limit,
        }
        if start_after is not None:
            options["start_after"] = start_after
        return list_campuses(**options)
    except InvalidPaginationCursorError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PAGINATION_CURSOR", "message": str(exc)},
        ) from exc


@router.get(
    "/{campus_id}",
    response_model=CampusResponse,
)
def get_campus_by_id(
    campus_id: str,
    campus_user: dict = Depends(get_active_campus_user),
):
    """Return campus by id."""
    campus = get_campus(campus_id)

    if campus is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CAMPUS_NOT_FOUND",
                "message": "Campus does not exist.",
            },
        )

    is_admin = campus_user["profile"].get("role") == UserRole.ADMIN.value

    if not campus["is_active"] and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CAMPUS_NOT_FOUND",
                "message": "Campus does not exist.",
            },
        )

    return campus


@router.patch(
    "/{campus_id}",
    response_model=CampusResponse,
    dependencies=[Depends(write_rate_limit)],
)
def update_existing_campus(
    campus_id: str,
    campus_data: CampusUpdate,
    _campus_user: dict = Depends(require_roles(UserRole.ADMIN)),
):
    """Update existing campus."""
    updates = campus_data.model_dump(exclude_unset=True)

    try:
        return update_campus(campus_id, updates)

    except CampusNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CAMPUS_NOT_FOUND",
                "message": "Campus does not exist.",
            },
        ) from exc

    except CampusCodeAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CAMPUS_CODE_ALREADY_EXISTS",
                "message": "A campus with this code already exists.",
            },
        ) from exc


@router.put(
    "/{campus_id}/members/{uid}",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(write_rate_limit)],
)
def assign_campus_member(
    campus_id: str,
    uid: str,
    campus_user: dict = Depends(require_roles(UserRole.ADMIN)),
):
    """Perform the assign campus member operation."""
    try:
        return assign_user_to_campus(
            campus_id=campus_id,
            uid=uid,
            actor_uid=campus_user["firebase_user"]["uid"],
        )

    except CampusNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "CAMPUS_NOT_FOUND",
                "message": "Campus does not exist.",
            },
        ) from exc

    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "USER_NOT_FOUND",
                "message": "User does not exist.",
            },
        ) from exc

    except CampusInactiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CAMPUS_INACTIVE",
                "message": "Cannot assign a user to an inactive campus.",
            },
        ) from exc
