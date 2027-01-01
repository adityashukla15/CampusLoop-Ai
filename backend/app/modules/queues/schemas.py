"""Provide schemas application functionality."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class QueueCreate(BaseModel):
    """Represent QueueCreate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    estimated_service_minutes: int = Field(default=5, ge=1, le=120)
    max_capacity: int | None = Field(default=None, ge=1, le=500)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Perform the normalize name operation."""
        normalized = value.strip()

        if len(normalized) < 2:
            raise ValueError(
                "Queue name must contain at least 2 non-whitespace characters."
            )

        return normalized


class QueueUpdate(BaseModel):
    """Represent QueueUpdate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    estimated_service_minutes: int | None = Field(default=None, ge=1, le=120)
    max_capacity: int | None = Field(default=None, ge=1, le=500)
    is_active: bool | None = None

    @field_validator("name", "estimated_service_minutes", "is_active", mode="before")
    @classmethod
    def reject_null_required_updates(cls, value):
        """Perform the reject null required updates operation."""
        if value is None:
            raise ValueError("This field cannot be null.")

        return value

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Perform the normalize name operation."""
        normalized = value.strip()

        if len(normalized) < 2:
            raise ValueError(
                "Queue name must contain at least 2 non-whitespace characters."
            )

        return normalized

    @model_validator(mode="after")
    def validate_non_empty_update(self):
        """Validate non empty update."""
        if not self.model_fields_set:
            raise ValueError("At least one queue field must be provided.")

        return self


class QueueResponse(BaseModel):
    """Represent QueueResponse data and behavior."""

    id: str
    campus_id: str
    name: str
    description: str | None = None
    estimated_service_minutes: int
    max_capacity: int | None = None
    is_active: bool
    is_paused: bool
    created_at: datetime
    updated_at: datetime
