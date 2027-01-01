"""Provide campuses v2 application functionality."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps_auth_v2 import get_auth_v2_user, require_auth_v2_roles
from app.core.rate_limit import WRITE_POLICY, rate_limit_dependency
from app.database.session import get_db
from app.models.identity import User, UserRole, UserStatus
from app.modules.auth.schemas import AdminUserResponse
from app.modules.campuses.postgres_service import (
    CampusCodeAlreadyExistsError,
    CampusInactiveError,
    CampusNotFoundError,
    CampusScopeError,
    PostgresCampusService,
    SelfCampusAssignmentError,
    UserNotFoundError,
)
from app.modules.campuses.schemas import CampusCreate, CampusResponse, CampusUpdate


router = APIRouter(prefix="/auth-v2/campuses", tags=["PostgreSQL Campus Management"])
write_rate_limit = rate_limit_dependency(WRITE_POLICY)


def http_error(status_code: int, code: str, message: str) -> HTTPException:
    """Perform the http error operation."""
    return HTTPException(
        status_code=status_code, detail={"code": code, "message": message}
    )


def service_error(exc: Exception) -> HTTPException:
    """Perform the service error operation."""
    if isinstance(exc, CampusCodeAlreadyExistsError):
        return http_error(
            409, "CAMPUS_CODE_ALREADY_EXISTS", "A campus with this code already exists."
        )
    if isinstance(exc, CampusNotFoundError):
        return http_error(404, "CAMPUS_NOT_FOUND", "Campus does not exist.")
    if isinstance(exc, UserNotFoundError):
        return http_error(404, "USER_NOT_FOUND", "User does not exist.")
    if isinstance(exc, CampusInactiveError):
        return http_error(
            409, "CAMPUS_INACTIVE", "Cannot assign a user to an inactive campus."
        )
    if isinstance(exc, CampusScopeError):
        return http_error(404, "USER_NOT_FOUND", "User does not exist.")
    if isinstance(exc, SelfCampusAssignmentError):
        return http_error(
            403,
            "SELF_CAMPUS_ASSIGNMENT",
            "Administrators cannot assign their own campus.",
        )
    return http_error(400, "INVALID_CAMPUS_REQUEST", "Campus request is invalid.")


async def parse_payload(request: Request, schema):
    """Parse payload."""
    try:
        return schema.model_validate(await request.json())
    except ValidationError:
        raise HTTPException(
            status_code=422,
            detail={"code": "VALIDATION_ERROR", "message": "Request data is invalid."},
        ) from None


@router.post(
    "",
    response_model=CampusResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(write_rate_limit)],
)
async def create_campus(
    request: Request,
    actor: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Create campus."""
    del actor
    payload = await parse_payload(request, CampusCreate)
    try:
        return await PostgresCampusService(db).create(payload.model_dump())
    except CampusCodeAlreadyExistsError as exc:
        raise service_error(exc) from exc


@router.get("", response_model=list[CampusResponse])
async def list_campuses(
    active_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=100),
    start_after: str | None = Query(default=None, min_length=1, max_length=1500),
    actor: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List campuses."""
    is_admin = actor.role == UserRole.ADMIN
    try:
        return await PostgresCampusService(db).list(
            actor=actor,
            is_admin=is_admin,
            active_only=active_only if is_admin else True,
            limit=limit,
            start_after=start_after,
        )
    except CampusNotFoundError as exc:
        raise http_error(
            400, "INVALID_PAGINATION_CURSOR", "Campus cursor is invalid."
        ) from exc


@router.get("/members", response_model=list[AdminUserResponse])
async def list_campus_members(
    limit: int = Query(default=50, ge=1, le=100),
    role: UserRole | None = None,
    status_filter: UserStatus | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None, max_length=200),
    unassigned: bool = False,
    actor: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """List campus members."""
    del actor
    return await PostgresCampusService(db).list_users(
        limit=limit,
        role=role.value if role else None,
        status=status_filter.value if status_filter else None,
        search=search,
        unassigned=unassigned,
    )


@router.get("/members/{uid}", response_model=AdminUserResponse)
async def get_campus_member(
    uid: str,
    actor: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Return campus member."""
    del actor
    try:
        return await PostgresCampusService(db).get_user(uid)
    except UserNotFoundError as exc:
        raise service_error(exc) from exc


@router.patch(
    "/members/{uid}",
    response_model=AdminUserResponse,
    dependencies=[Depends(write_rate_limit)],
)
async def update_campus_member(
    uid: str,
    request: Request,
    actor: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update campus member."""
    del actor
    try:
        payload = await request.json()
        allowed = {}
        if "role" in payload:
            allowed["role"] = payload["role"]
        if "status" in payload:
            allowed["status"] = payload["status"]
        if not allowed:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "NO_MEMBER_CHANGES",
                    "message": "At least role or status must be provided.",
                },
            )
        return await PostgresCampusService(db).update_user(uid, allowed)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "VALIDATION_ERROR", "message": str(exc)},
        ) from exc
    except UserNotFoundError as exc:
        raise service_error(exc) from exc


@router.get("/members/{uid}/assignments")
async def list_assignment_history(
    uid: str,
    actor: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """List assignment history."""
    try:
        return await PostgresCampusService(db).assignment_history(uid, actor=actor)
    except (UserNotFoundError, CampusScopeError) as exc:
        raise service_error(exc) from exc


@router.get("/{campus_id}", response_model=CampusResponse)
async def get_campus(
    campus_id: str,
    actor: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Return campus."""
    try:
        return await PostgresCampusService(db).get(
            campus_id,
            actor=actor,
            is_admin=actor.role == UserRole.ADMIN,
        )
    except CampusNotFoundError as exc:
        raise service_error(exc) from exc


@router.patch(
    "/{campus_id}",
    response_model=CampusResponse,
    dependencies=[Depends(write_rate_limit)],
)
async def update_campus(
    campus_id: str,
    request: Request,
    actor: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update campus."""
    del actor
    payload = await parse_payload(request, CampusUpdate)
    updates = payload.model_dump(exclude_unset=True)
    if "address" in updates and updates["address"] is not None:
        updates["address"] = updates["address"]
    try:
        return await PostgresCampusService(db).update(campus_id, updates)
    except (CampusNotFoundError, CampusCodeAlreadyExistsError) as exc:
        raise service_error(exc) from exc


@router.put(
    "/{campus_id}/members/{uid}",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(write_rate_limit)],
)
async def assign_member(
    campus_id: str,
    uid: str,
    actor: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Perform the assign member operation."""
    try:
        return await PostgresCampusService(db).assign(
            campus_id=campus_id,
            target_id=uid,
            actor=actor,
        )
    except (
        CampusNotFoundError,
        UserNotFoundError,
        CampusInactiveError,
        SelfCampusAssignmentError,
    ) as exc:
        raise service_error(exc) from exc
