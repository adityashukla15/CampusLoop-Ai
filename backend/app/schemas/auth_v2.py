"""Provide auth v2 application functionality."""

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)


class AuthV2Role(str, Enum):
    """Represent AuthV2Role data and behavior."""

    STUDENT = "STUDENT"
    FACULTY = "FACULTY"
    STAFF = "STAFF"
    ADMIN = "ADMIN"


class AuthV2Status(str, Enum):
    """Represent AuthV2Status data and behavior."""

    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class RegistrationRequest(BaseModel):
    """Represent RegistrationRequest data and behavior."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    password_confirmation: str

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Perform the normalize name operation."""
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("Name must contain at least two characters.")
        return normalized

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        """Perform the normalize email operation."""
        return str(value).strip().lower()

    @model_validator(mode="after")
    def validate_password_confirmation(self):
        """Validate password confirmation."""
        if self.password != self.password_confirmation:
            raise ValueError("Password confirmation does not match.")
        return self


class LoginRequest(BaseModel):
    """Represent LoginRequest data and behavior."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        """Perform the normalize email operation."""
        return str(value).strip().lower()


class ProfileUpdateRequest(BaseModel):
    """Represent ProfileUpdateRequest data and behavior."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    photo_url: str | None = Field(default=None, max_length=2048)
    department: str | None = Field(default=None, max_length=100)
    year: int | None = Field(default=None, ge=1, le=10)


class PasswordResetRequest(BaseModel):
    """Represent PasswordResetRequest data and behavior."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        """Perform the normalize email operation."""
        return str(value).strip().lower()


class PasswordResetConfirmRequest(BaseModel):
    """Represent PasswordResetConfirmRequest data and behavior."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=4096)
    password: str = Field(min_length=12, max_length=128)
    password_confirmation: str

    @model_validator(mode="after")
    def validate_password_confirmation(self):
        """Validate password confirmation."""
        if self.password != self.password_confirmation:
            raise ValueError("Password confirmation does not match.")
        return self


class AuthProfileResponse(BaseModel):
    """Represent AuthProfileResponse data and behavior."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    display_name: str | None = None
    photo_url: str | None = None
    role: AuthV2Role
    status: AuthV2Status
    email_verified: bool
    campus_id: UUID | None = None
    department: str | None = None
    year: int | None = None
    created_at: datetime
    updated_at: datetime


class AuthV2TokenResponse(BaseModel):
    """Represent AuthV2TokenResponse data and behavior."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    profile: AuthProfileResponse
