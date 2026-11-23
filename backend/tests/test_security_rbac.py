import pytest
from fastapi import HTTPException

from app.core.security import require_roles
from app.modules.auth.enums import UserRole


def make_campus_user(role: UserRole):
    return {
        "firebase_user": {
            "uid": "test-user-123",
            "email": "test@example.com",
        },
        "profile": {
            "uid": "test-user-123",
            "role": role.value,
            "status": "ACTIVE",
        },
    }


@pytest.mark.parametrize("role", list(UserRole))
def test_user_with_allowed_role_is_authorized(role):
    campus_user = make_campus_user(role)

    role_checker = require_roles(role)
    result = role_checker(campus_user)

    assert result == campus_user


@pytest.mark.parametrize(
    "current_role,allowed_role",
    [
        (UserRole.STUDENT, UserRole.ADMIN),
        (UserRole.FACULTY, UserRole.STAFF),
        (UserRole.STAFF, UserRole.ADMIN),
        (UserRole.ADMIN, UserRole.STUDENT),
    ],
)
def test_user_with_unauthorized_role_is_blocked(
    current_role,
    allowed_role,
):
    campus_user = make_campus_user(current_role)

    role_checker = require_roles(allowed_role)

    with pytest.raises(HTTPException) as exc_info:
        role_checker(campus_user)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["code"] == "INSUFFICIENT_PERMISSIONS"


def test_multiple_allowed_roles_are_supported():
    campus_user = make_campus_user(UserRole.STAFF)

    role_checker = require_roles(
        UserRole.ADMIN,
        UserRole.STAFF,
    )

    result = role_checker(campus_user)

    assert result == campus_user


def test_role_not_in_multiple_allowed_roles_is_blocked():
    campus_user = make_campus_user(UserRole.STUDENT)

    role_checker = require_roles(
        UserRole.ADMIN,
        UserRole.STAFF,
    )

    with pytest.raises(HTTPException) as exc_info:
        role_checker(campus_user)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["code"] == "INSUFFICIENT_PERMISSIONS"


def test_empty_allowed_roles_are_rejected():
    with pytest.raises(ValueError):
        require_roles()
