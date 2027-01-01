"""Provide schemas application functionality."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class NotificationType(str, Enum):
    """Represent NotificationType data and behavior."""

    QUEUE_JOINED = "QUEUE_JOINED"
    QUEUE_SERVING = "QUEUE_SERVING"
    QUEUE_COMPLETED = "QUEUE_COMPLETED"
    QUEUE_CANCELLED = "QUEUE_CANCELLED"
    QUEUE_APPROACHING = "QUEUE_APPROACHING"
    QUEUE_DELAYED = "QUEUE_DELAYED"
    QUEUE_OVERLOADED = "QUEUE_OVERLOADED"
    SYSTEM = "SYSTEM"


class NotificationCreate(BaseModel):
    """Represent NotificationCreate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=128)
    type: NotificationType
    title: str = Field(min_length=1, max_length=150)
    body: str = Field(min_length=1, max_length=1000)
    event_key: str = Field(min_length=1, max_length=200)
    data: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class NotificationResponse(BaseModel):
    """Represent NotificationResponse data and behavior."""

    id: str
    type: NotificationType
    title: str
    body: str
    data: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    is_read: bool
    created_at: datetime
    read_at: datetime | None = None


class NotificationListResponse(BaseModel):
    """Represent NotificationListResponse data and behavior."""

    items: list[NotificationResponse]
    unread_count: int
    total: int


class NotificationUnreadCountResponse(BaseModel):
    """Represent NotificationUnreadCountResponse data and behavior."""

    unread_count: int = Field(ge=0)


class NotificationMarkAllReadResponse(BaseModel):
    """Represent NotificationMarkAllReadResponse data and behavior."""

    updated_count: int = Field(ge=0)


class NotificationOutboxProcessResponse(BaseModel):
    """Represent NotificationOutboxProcessResponse data and behavior."""

    processed: int = Field(ge=0)
    sent: int = Field(ge=0)
    suppressed: int = Field(ge=0)
    retried: int = Field(ge=0)
    failed: int = Field(ge=0)
    skipped: int = Field(ge=0)


class DevicePlatform(str, Enum):
    """Represent DevicePlatform data and behavior."""

    ANDROID = "ANDROID"
    IOS = "IOS"
    WEB = "WEB"


class DeviceRegisterRequest(BaseModel):
    """Represent DeviceRegisterRequest data and behavior."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=4096)
    platform: DevicePlatform


class DeviceResponse(BaseModel):
    """Represent DeviceResponse data and behavior."""

    device_id: str
    platform: DevicePlatform
    is_active: bool


class DeviceListResponse(BaseModel):
    """Represent DeviceListResponse data and behavior."""

    items: list[DeviceResponse]
    total: int = Field(ge=0)


class DeviceDeleteResponse(BaseModel):
    """Represent DeviceDeleteResponse data and behavior."""

    message: str


class NotificationPreferencesUpdate(BaseModel):
    """Represent NotificationPreferencesUpdate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    push_enabled: bool | None = None
    enabled_types: dict[NotificationType, bool] | None = None

    @model_validator(mode="after")
    def validate_non_empty_update(self):
        """Validate non empty update."""
        if not self.model_fields_set:
            raise ValueError("At least one preference must be provided.")

        if any(
            getattr(self, field_name) is None for field_name in self.model_fields_set
        ):
            raise ValueError("Preference values cannot be null.")

        return self


class NotificationPreferencesResponse(BaseModel):
    """Represent NotificationPreferencesResponse data and behavior."""

    push_enabled: bool
    enabled_types: dict[NotificationType, bool]
    updated_at: datetime | None = None
