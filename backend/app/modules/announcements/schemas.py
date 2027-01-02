"""Provide schemas application functionality."""

from datetime import datetime, timezone
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.modules.announcements.enums import (
    AnnouncementCategory,
    AnnouncementPriority,
    AnnouncementStatus,
    AudienceRole,
)


class AnnouncementValidationMixin(BaseModel):
    """Share announcement text, audience, and expiry validation."""

    @field_validator("title", "body", check_fields=False)
    @classmethod
    def normalize_text(cls, value: str | None) -> str:
        """Strip announcement text and reject empty or null values."""
        if value is None:
            raise ValueError("This field cannot be null.")
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be empty.")
        return normalized

    @field_validator("target_roles", check_fields=False)
    @classmethod
    def validate_target_roles(
        cls,
        value: list[Any] | None,
    ) -> list[Any] | None:
        """Require and deduplicate any provided audience roles."""
        if value is not None:
            if not value:
                raise ValueError("At least one target role is required.")
            return list(dict.fromkeys(value))
        return value

    @field_validator("expires_at", check_fields=False)
    @classmethod
    def validate_expiry(cls, value: datetime | None) -> datetime | None:
        """Require any announcement expiry to be aware and in the future."""
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Expiry datetime must include a timezone.")
            if value <= datetime.now(timezone.utc):
                raise ValueError("Expiry datetime must be in the future.")
            return cls._normalize_expiry_timezone(value)
        return value

    @classmethod
    def _normalize_expiry_timezone(cls, value: datetime) -> datetime:
        """Normalize an expiry value according to the schema's API contract."""
        return value


class PostgresAnnouncementValidationMixin(AnnouncementValidationMixin):
    """Share validation while normalizing PostgreSQL API expiry values to UTC."""

    @classmethod
    def _normalize_expiry_timezone(cls, value: datetime) -> datetime:
        """Normalize PostgreSQL announcement expiry values to UTC."""
        return value.astimezone(timezone.utc)


class AnnouncementUpdateValidationMixin(AnnouncementValidationMixin):
    """Share null-field and non-empty-payload checks for announcement updates."""

    @field_validator(
        "category",
        "priority",
        "target_roles",
        check_fields=False,
        mode="before",
    )
    @classmethod
    def reject_null_values(cls, value: Any) -> Any:
        """Reject explicit nulls for update fields that cannot be cleared."""
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @model_validator(mode="after")
    def validate_non_empty_update(self):
        """Require at least one explicitly supplied update field."""
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        return self


class PostgresAnnouncementUpdateValidationMixin(AnnouncementUpdateValidationMixin):
    """Share update validation and normalize PostgreSQL expiry values to UTC."""

    @classmethod
    def _normalize_expiry_timezone(cls, value: datetime) -> datetime:
        """Normalize PostgreSQL announcement expiry values to UTC."""
        return value.astimezone(timezone.utc)


class AnnouncementCreate(AnnouncementValidationMixin):
    """Represent AnnouncementCreate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=180)
    body: str = Field(min_length=5, max_length=10000)
    category: AnnouncementCategory = AnnouncementCategory.GENERAL
    priority: AnnouncementPriority = AnnouncementPriority.NORMAL
    target_roles: list[AudienceRole] = Field(
        default_factory=lambda: [
            AudienceRole.STUDENT,
            AudienceRole.FACULTY,
            AudienceRole.STAFF,
        ]
    )
    expires_at: datetime | None = None


class AnnouncementUpdate(AnnouncementUpdateValidationMixin):
    """Represent AnnouncementUpdate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=180)
    body: str | None = Field(default=None, min_length=5, max_length=10000)
    category: AnnouncementCategory | None = None
    priority: AnnouncementPriority | None = None
    target_roles: list[AudienceRole] | None = None
    expires_at: datetime | None = None


class AnnouncementResponse(BaseModel):
    """Represent AnnouncementResponse data and behavior."""

    id: str
    campus_id: str
    title: str
    body: str
    category: AnnouncementCategory
    priority: AnnouncementPriority
    target_roles: list[AudienceRole]
    status: AnnouncementStatus
    created_by: str
    updated_by: str | None = None
    published_at: datetime | None = None
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
