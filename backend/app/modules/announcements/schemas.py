from datetime import datetime, timezone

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


class AnnouncementCreate(BaseModel):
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

    @field_validator("title", "body")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be empty.")
        return normalized

    @field_validator("target_roles")
    @classmethod
    def validate_target_roles(
        cls,
        value: list[AudienceRole],
    ) -> list[AudienceRole]:
        if not value:
            raise ValueError("At least one target role is required.")
        return list(dict.fromkeys(value))

    @field_validator("expires_at")
    @classmethod
    def validate_expiry(cls, value: datetime | None):
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Expiry datetime must include a timezone.")
            if value <= datetime.now(timezone.utc):
                raise ValueError("Expiry datetime must be in the future.")
        return value


class AnnouncementUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=180)
    body: str | None = Field(default=None, min_length=5, max_length=10000)
    category: AnnouncementCategory | None = None
    priority: AnnouncementPriority | None = None
    target_roles: list[AudienceRole] | None = None
    expires_at: datetime | None = None

    @field_validator("title", "body")
    @classmethod
    def normalize_text(cls, value: str | None):
        if value is None:
            raise ValueError("This field cannot be null.")
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be empty.")
        return normalized

    @field_validator("category", "priority", "target_roles", mode="before")
    @classmethod
    def reject_null_values(cls, value):
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @field_validator("target_roles")
    @classmethod
    def validate_target_roles(
        cls,
        value: list[AudienceRole] | None,
    ):
        if value is not None:
            if not value:
                raise ValueError("At least one target role is required.")
            return list(dict.fromkeys(value))
        return value

    @field_validator("expires_at")
    @classmethod
    def validate_expiry(cls, value: datetime | None):
        if value is not None:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Expiry datetime must include a timezone.")
            if value <= datetime.now(timezone.utc):
                raise ValueError("Expiry datetime must be in the future.")
        return value

    @model_validator(mode="after")
    def validate_non_empty_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        return self


class AnnouncementResponse(BaseModel):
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
