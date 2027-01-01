"""Provide auth v2 application functionality."""

from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps_auth_v2 import (
    get_auth_v2_user,
    require_auth_v2_roles,
    require_auth_v2_csrf,
)
from app.core.auth_v2 import generate_token
from app.core.config import settings
from app.core.email import EmailDeliveryError, send_password_reset_email
from app.core.rate_limit import AUTH_POLICY, WRITE_POLICY, rate_limit_dependency
from app.database.session import get_db
from app.models.identity import AuthSession, User, UserRole
from app.modules.auth_v2.service import AuthV2Error, AuthV2Service
from app.schemas.auth_v2 import (
    AuthV2TokenResponse,
    AuthProfileResponse,
    LoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    ProfileUpdateRequest,
    RegistrationRequest,
)


router = APIRouter(prefix="/auth-v2", tags=["Authentication V2"])
logger = logging.getLogger(__name__)
auth_rate_limit = rate_limit_dependency(AUTH_POLICY)
write_rate_limit = rate_limit_dependency(WRITE_POLICY)


def http_error(exc: AuthV2Error) -> HTTPException:
    """Perform the http error operation."""
    return HTTPException(
        status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
    )


def set_auth_cookies(response: Response, raw_refresh: str) -> None:
    """Perform the set auth cookies operation."""
    csrf_token = generate_token()
    max_age = settings.AUTH_V2_REFRESH_TOKEN_DAYS * 24 * 60 * 60
    response.set_cookie(
        key=settings.AUTH_V2_COOKIE_NAME,
        value=raw_refresh,
        httponly=True,
        secure=settings.AUTH_V2_COOKIE_SECURE,
        samesite=settings.AUTH_V2_COOKIE_SAMESITE,
        max_age=max_age,
        path="/api/v1/auth-v2",
    )
    response.set_cookie(
        key=settings.AUTH_V2_CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=settings.AUTH_V2_COOKIE_SECURE,
        samesite=settings.AUTH_V2_COOKIE_SAMESITE,
        max_age=max_age,
        path="/",
    )


def validate_json_request(
    data: dict, model: type, aliases: tuple[str, ...] = ()
) -> object:
    """Validate json request."""
    if len(aliases) == 1 and aliases[0] in data:
        data = data[aliases[0]]
    try:
        return model.model_validate(data)
    except ValidationError:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "VALIDATION_ERROR",
                "message": "Request data is invalid.",
            },
        ) from None


def clear_auth_cookies(response: Response) -> None:
    """Perform the clear auth cookies operation."""
    response.delete_cookie(settings.AUTH_V2_COOKIE_NAME, path="/api/v1/auth-v2")
    response.delete_cookie(settings.AUTH_V2_CSRF_COOKIE_NAME, path="/")


@router.post(
    "/register",
    response_model=AuthV2TokenResponse,
    dependencies=[Depends(auth_rate_limit)],
    status_code=201,
)
async def register(
    request: Request, response: Response, db: AsyncSession = Depends(get_db)
):
    """Perform the register operation."""
    data = await request.json()
    registration = validate_json_request(data, RegistrationRequest, ("registration",))
    service = AuthV2Service(db)
    try:
        user, session, access_token, refresh_token = await service.register(
            registration.name,
            str(registration.email).lower(),
            registration.password,
        )
    except AuthV2Error as exc:
        raise http_error(exc) from exc
    except IntegrityError:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "EMAIL_ALREADY_EXISTS",
                "message": "An account with this email already exists.",
            },
        ) from None

    set_auth_cookies(response, refresh_token)
    return {
        "access_token": access_token,
        "expires_in": settings.AUTH_V2_ACCESS_TOKEN_MINUTES * 60,
        "profile": user,
    }


@router.post(
    "/login",
    response_model=AuthV2TokenResponse,
    dependencies=[Depends(auth_rate_limit)],
)
async def login(
    request: Request, response: Response, db: AsyncSession = Depends(get_db)
):
    """Perform the login operation."""
    data = await request.json()
    credentials = validate_json_request(data, LoginRequest, ("credentials",))
    try:
        user, session, access_token, refresh_token = await AuthV2Service(db).login(
            str(credentials.email).lower(), credentials.password
        )
    except AuthV2Error as exc:
        raise http_error(exc) from exc

    set_auth_cookies(response, refresh_token)
    return {
        "access_token": access_token,
        "expires_in": settings.AUTH_V2_ACCESS_TOKEN_MINUTES * 60,
        "profile": user,
    }


@router.post(
    "/refresh",
    response_model=AuthV2TokenResponse,
    dependencies=[Depends(require_auth_v2_csrf), Depends(auth_rate_limit)],
)
async def refresh(
    request: Request, response: Response, db: AsyncSession = Depends(get_db)
):
    """Perform the refresh operation."""
    raw_refresh = request.cookies.get(settings.AUTH_V2_COOKIE_NAME)
    if not raw_refresh:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "INVALID_REFRESH_TOKEN",
                "message": "Refresh token is missing.",
            },
        )
    try:
        user, session, access_token, refresh_token = await AuthV2Service(
            db
        ).rotate_refresh(raw_refresh)
    except AuthV2Error as exc:
        clear_auth_cookies(response)
        raise http_error(exc) from exc

    set_auth_cookies(response, refresh_token)
    return {
        "access_token": access_token,
        "expires_in": settings.AUTH_V2_ACCESS_TOKEN_MINUTES * 60,
        "profile": user,
    }


@router.post(
    "/logout", dependencies=[Depends(require_auth_v2_csrf), Depends(auth_rate_limit)]
)
async def logout(
    request: Request, response: Response, db: AsyncSession = Depends(get_db)
):
    """Perform the logout operation."""
    raw_refresh = request.cookies.get(settings.AUTH_V2_COOKIE_NAME)
    if not raw_refresh:
        clear_auth_cookies(response)
        raise HTTPException(
            status_code=401,
            detail={
                "code": "INVALID_REFRESH_TOKEN",
                "message": "Refresh token is missing.",
            },
        )
    try:
        await AuthV2Service(db).logout(raw_refresh)
    except AuthV2Error as exc:
        raise http_error(exc) from exc
    clear_auth_cookies(response)
    return {"message": "Logged out."}


@router.post("/logout-all", dependencies=[Depends(write_rate_limit)])
async def logout_all(
    response: Response,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Perform the logout all operation."""
    revoked = await AuthV2Service(db).logout_all(user.id)
    clear_auth_cookies(response)
    return {"revoked_sessions": revoked}


@router.get("/profile", response_model=AuthProfileResponse)
async def get_profile(user: User = Depends(get_auth_v2_user)):
    """Return profile."""
    return user


@router.patch(
    "/profile",
    response_model=AuthProfileResponse,
    dependencies=[Depends(write_rate_limit)],
)
async def update_profile(
    request: Request,
    user: User = Depends(get_auth_v2_user),
    db: AsyncSession = Depends(get_db),
):
    """Update profile."""
    data = await request.json()
    profile_update = validate_json_request(
        data, ProfileUpdateRequest, ("profile_update",)
    )
    updates = profile_update.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "NO_PROFILE_CHANGES",
                "message": "At least one field must be provided.",
            },
        )
    for field, value in updates.items():
        setattr(user, field, value)
    await db.commit()
    await db.refresh(user)
    return user


@router.get("/sessions")
async def list_sessions(
    user: User = Depends(get_auth_v2_user), db: AsyncSession = Depends(get_db)
):
    """List sessions."""
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(AuthSession)
        .where(
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
        .order_by(AuthSession.created_at.desc())
    )
    sessions = result.scalars().all()
    return {
        "items": [
            {
                "id": str(session.id),
                "session_name": session.session_name,
                "created_at": session.created_at,
                "expires_at": session.expires_at,
            }
            for session in sessions
        ],
        "total": len(sessions),
    }


@router.post("/password-reset/request", dependencies=[Depends(auth_rate_limit)])
async def request_password_reset(request: Request, db: AsyncSession = Depends(get_db)):
    """Perform the request password reset operation."""
    data = await request.json()
    reset_request = validate_json_request(
        data, PasswordResetRequest, ("reset_request",)
    )
    service = AuthV2Service(db)
    raw_token = await service.request_password_reset(str(reset_request.email).lower())
    if raw_token is not None:
        try:
            await send_password_reset_email(
                str(reset_request.email).lower(),
                raw_token,
            )
        except EmailDeliveryError as exc:
            logger.error(
                "Password reset email delivery failed error_type=%s",
                type(exc.__cause__ or exc).__name__,
            )
            await service.invalidate_password_reset_token(raw_token)
    return {
        "message": "If an account exists, password reset instructions will be sent."
    }


@router.post("/password-reset/confirm", dependencies=[Depends(auth_rate_limit)])
async def confirm_password_reset(request: Request, db: AsyncSession = Depends(get_db)):
    """Perform the confirm password reset operation."""
    try:
        data = await request.json()
        reset_confirm = validate_json_request(
            data, PasswordResetConfirmRequest, ("reset_confirm",)
        )
        await AuthV2Service(db).confirm_password_reset(
            reset_confirm.token, reset_confirm.password
        )
    except AuthV2Error as exc:
        raise http_error(exc) from exc
    return {"message": "Password reset completed. Existing sessions were revoked."}


@router.get("/admin/guard-check")
async def admin_guard_check(
    user: User = Depends(require_auth_v2_roles(UserRole.ADMIN)),
):
    """Perform the admin guard check operation."""
    return {"authorized": True, "role": user.role.value}
