from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.auth.enums import UserRole, UserStatus


class UserProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    photo_url: str | None = Field(default=None, max_length=2048)
    department: str | None = Field(default=None, max_length=100)
    year: int | None = Field(default=None, ge=1, le=10)



class AdminUserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: UserRole | None = None
    status: UserStatus | None = None
    campus_id: str | None = Field(default=None, min_length=1, max_length=128)


class AdminUserResponse(BaseModel):
    uid: str
    email: str | None = None
    display_name: str | None = None
    role: UserRole
    status: UserStatus
    campus_id: str | None = None
    campus_name: str | None = None
    department: str | None = None
    year: int | None = None
    created_at: datetime
    updated_at: datetime


class UserProfileResponse(BaseModel):
    uid: str
    email: str | None = None
    display_name: str | None = None
    photo_url: str | None = None
    role: UserRole
    status: UserStatus
    email_verified: bool = False
    department: str | None = None
    year: int | None = None
    campus_id: str | None = None
    campus_name: str | None = None
    campus_is_active: bool | None = None
    created_at: datetime
    updated_at: datetime
