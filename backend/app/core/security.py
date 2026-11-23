from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth
from firebase_admin.exceptions import FirebaseError

from app.core.firebase import get_firebase_app
from app.modules.auth.enums import UserStatus
from app.modules.auth.service import get_user_profile


bearer_scheme = HTTPBearer(auto_error=False)


def authentication_error(code: str, message: str) -> HTTPException:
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
            "email_verified": bool(
                decoded_token.get("email_verified", False)
            ),
        }

    except auth.ExpiredIdTokenError:
        raise authentication_error(
            "TOKEN_EXPIRED",
            "Authentication token has expired. Please sign in again.",
        )

    except auth.RevokedIdTokenError:
        raise authentication_error(
            "TOKEN_REVOKED",
            "Authentication token has been revoked. Please sign in again.",
        )

    except auth.UserDisabledError:
        raise authentication_error(
            "USER_DISABLED",
            "This Firebase account has been disabled.",
        )

    except auth.InvalidIdTokenError:
        raise authentication_error(
            "INVALID_TOKEN",
            "Authentication token is invalid.",
        )

    except ValueError:
        raise authentication_error(
            "INVALID_TOKEN",
            "Authentication token is invalid.",
        )

    except FirebaseError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTH_SERVICE_UNAVAILABLE",
                "message": "Authentication service is temporarily unavailable.",
            },
        )

    except RuntimeError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTH_NOT_CONFIGURED",
                "message": "Authentication service is not configured.",
            },
        )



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
