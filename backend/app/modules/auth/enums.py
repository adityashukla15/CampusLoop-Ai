"""Provide enums application functionality."""

from enum import Enum


class UserRole(str, Enum):
    """Represent UserRole data and behavior."""

    STUDENT = "STUDENT"
    FACULTY = "FACULTY"
    STAFF = "STAFF"
    ADMIN = "ADMIN"


class UserStatus(str, Enum):
    """Represent UserStatus data and behavior."""

    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
