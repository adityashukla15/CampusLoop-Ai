"""Provide security application functionality."""

from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth
from firebase_admin.exceptions import FirebaseError

from app.core.firebase import get_firebase_app
from app.modules.auth.enums import UserRole, UserStatus
from app.modules.auth.service import get_user_profile


bearer_scheme = HTTPBearer(auto_error=False)


def authentication_error(code: str, message: str) -> HTTPException:
    """Perform the authentication error operation."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "code": code,
            "message": message,
        },
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    """
    Verify Firebase ID token and return authenticated user claims.
    """

    if credentials is None:
        raise authentication_error(
            "MISSING_TOKEN",
            "Authentication token is required.",
        )

    if credentials.scheme.lower() != "bearer":
        raise authentication_error(
            "INVALID_AUTH_SCHEME",
            "Use Bearer authentication.",
        )

    if not credentials.credentials.strip():
        raise authentication_error(
            "MISSING_TOKEN",
            "Authentication token is required.",
        )

    try:
        firebase_app = get_firebase_app()

        decoded_token = auth.verify_id_token(
            credentials.credentials,
            app=firebase_app,
            check_revoked=True,
        )

        uid = decoded_token.get("uid") or decoded_token.get("sub")

        if not uid:
            raise authentication_error(
                "INVALID_TOKEN",
                "Authentication token does not contain a valid user identity.",
            )

        # Return normalized Firebase user claims.
        return {
            **decoded_token,
            "uid": uid,
            "email": decoded_token.get("email"),
            "email_verified": bool(decoded_token.get("email_verified", False)),
        }

    except auth.ExpiredIdTokenError:
        raise authentication_error(
            "TOKEN_EXPIRED",
            "Authentication token has expired. Please sign in again.",
        ) from None

    except auth.RevokedIdTokenError:
        raise authentication_error(
            "TOKEN_REVOKED",
            "Authentication token has been revoked. Please sign in again.",
        ) from None

    except auth.UserDisabledError:
        raise authentication_error(
            "USER_DISABLED",
            "This Firebase account has been disabled.",
        ) from None

    except auth.InvalidIdTokenError:
        raise authentication_error(
            "INVALID_TOKEN",
            "Authentication token is invalid.",
        ) from None

    except ValueError:
        raise authentication_error(
            "INVALID_TOKEN",
            "Authentication token is invalid.",
        ) from None

    except FirebaseError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTH_SERVICE_UNAVAILABLE",
                "message": "Authentication service is temporarily unavailable.",
            },
        ) from None

    except RuntimeError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTH_NOT_CONFIGURED",
                "message": "Authentication service is not configured.",
            },
        ) from None


def get_active_campus_user(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Verify that the authenticated Firebase user has an ACTIVE
    CampusLoop profile.

    Returns both Firebase claims and the CampusLoop profile.
    """

    profile = get_user_profile(current_user["uid"])

    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PROFILE_NOT_FOUND",
                "message": "CampusLoop profile does not exist. Please sync your profile.",
            },
        )

    if profile.get("status") != UserStatus.ACTIVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "ACCOUNT_SUSPENDED",
                "message": "Your CampusLoop account is not active.",
            },
        )

    return {
        "firebase_user": current_user,
        "profile": profile,
    }


def require_roles(*allowed_roles: UserRole):
    """
    Create a dependency that restricts access to specific CampusLoop roles.

    Example:
        Depends(require_roles(UserRole.ADMIN))
        Depends(require_roles(UserRole.ADMIN, UserRole.STAFF))
    """

    if not allowed_roles:
        raise ValueError("At least one allowed role must be provided.")

    allowed_role_values = {role.value for role in allowed_roles}

    def role_checker(
        campus_user: dict[str, Any] = Depends(get_active_campus_user),
    ) -> dict[str, Any]:
        """Perform the role checker operation."""
        profile = campus_user["profile"]
        current_role = profile.get("role")

        if current_role not in allowed_role_values:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "INSUFFICIENT_PERMISSIONS",
                    "message": "You do not have permission to access this resource.",
                },
            )

        return campus_user

    return role_checker


def require_campus_manager():
    """Create the role guard shared by campus-level managers."""
    return require_roles(UserRole.ADMIN, UserRole.FACULTY, UserRole.STAFF)


def campus_not_assigned_error(message: str) -> HTTPException:
    """Build the consistent forbidden response for users without a campus."""
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "CAMPUS_NOT_ASSIGNED", "message": message},
    )
