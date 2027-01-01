"""Provide schemas application functionality."""

from datetime import datetime, timezone

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.modules.announcements.enums import AudienceRole
from app.modules.events.enums import EventCategory, EventStatus


class EventCreate(BaseModel):
    """Represent EventCreate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=180)
    description: str = Field(min_length=5, max_length=10000)
    category: EventCategory = EventCategory.OTHER
    location: str = Field(min_length=2, max_length=250)
    starts_at: datetime
    ends_at: datetime
    registration_deadline: datetime | None = None
    capacity: int | None = Field(default=None, ge=1, le=100000)
    target_roles: list[AudienceRole] = Field(
        default_factory=lambda: [
            AudienceRole.STUDENT,
            AudienceRole.FACULTY,
            AudienceRole.STAFF,
        ]
    )

    @field_validator("title", "description", "location")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        """Perform the normalize text operation."""
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be empty.")
        return normalized

    @field_validator("starts_at", "ends_at", "registration_deadline")
    @classmethod
    def require_timezone(cls, value: datetime | None):
        """Perform the require timezone operation."""
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Datetime must include a timezone.")
        return value

    @field_validator("target_roles")
    @classmethod
    def validate_target_roles(
        cls,
        value: list[AudienceRole],
    ) -> list[AudienceRole]:
        """Validate target roles."""
        if not value:
            raise ValueError("At least one target role is required.")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def validate_event_dates(self):
        """Validate event dates."""
        if self.ends_at <= self.starts_at:
            raise ValueError("Event end time must be after start time.")

        if (
            self.registration_deadline is not None
            and self.registration_deadline > self.starts_at
        ):
            raise ValueError("Registration deadline cannot be after event start time.")

        if self.starts_at <= datetime.now(timezone.utc):
            raise ValueError("Event start time must be in the future.")

        return self


class EventUpdate(BaseModel):
    """Represent EventUpdate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=180)
    description: str | None = Field(default=None, min_length=5, max_length=10000)
    category: EventCategory | None = None
    location: str | None = Field(default=None, min_length=2, max_length=250)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    registration_deadline: datetime | None = None
    capacity: int | None = Field(default=None, ge=1, le=100000)
    target_roles: list[AudienceRole] | None = None

    @field_validator("title", "description", "location")
    @classmethod
    def normalize_text(cls, value: str | None):
        """Perform the normalize text operation."""
        if value is None:
            raise ValueError("This field cannot be null.")
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be empty.")
        return normalized

    @field_validator(
        "category",
        "starts_at",
        "ends_at",
        "target_roles",
        mode="before",
    )
    @classmethod
    def reject_null_values(cls, value):
        """Perform the reject null values operation."""
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @field_validator("starts_at", "ends_at", "registration_deadline")
    @classmethod
    def require_timezone(cls, value: datetime | None):
        """Perform the require timezone operation."""
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Datetime must include a timezone.")
        return value

    @field_validator("target_roles")
    @classmethod
    def validate_target_roles(
        cls,
        value: list[AudienceRole] | None,
    ):
        """Validate target roles."""
        if value is not None:
            if not value:
                raise ValueError("At least one target role is required.")
            return list(dict.fromkeys(value))
        return value

    @model_validator(mode="after")
    def validate_non_empty_update(self):
        """Validate non empty update."""
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and self.ends_at <= self.starts_at
        ):
            raise ValueError("Event end time must be after start time.")
        if (
            self.registration_deadline is not None
            and self.starts_at is not None
            and self.registration_deadline > self.starts_at
        ):
            raise ValueError("Registration deadline cannot be after event start time.")
        return self


class EventResponse(BaseModel):
    """Represent EventResponse data and behavior."""

    id: str
    campus_id: str
    title: str
    description: str
    category: EventCategory
    location: str
    starts_at: datetime
    ends_at: datetime
    registration_deadline: datetime | None = None
    capacity: int | None = None
    target_roles: list[AudienceRole]
    status: EventStatus
    created_by: str
    registered_count: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime


class EventRegistrationResponse(BaseModel):
    """Represent EventRegistrationResponse data and behavior."""

    event_id: str
    registered: bool
    user_id: str
    registered_at: datetime | None = None


class EventRegistrationStatusResponse(BaseModel):
    """Represent EventRegistrationStatusResponse data and behavior."""

    event_id: str
    registered: bool


class EventRegistrationCountReconciliationResponse(BaseModel):
    """Represent EventRegistrationCountReconciliationResponse data and behavior."""

    event_id: str
    campus_id: str
    stored_count: int | None
    actual_count: int
    changed: bool


class EventAttendeeResponse(BaseModel):
    """Represent EventAttendeeResponse data and behavior."""

    user_id: str
    registered_at: datetime | None = None
