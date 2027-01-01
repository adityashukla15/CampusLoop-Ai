"""Provide schemas application functionality."""

from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class CampusAddress(BaseModel):
    """Represent CampusAddress data and behavior."""

    model_config = ConfigDict(extra="forbid")

    address_line1: str = Field(min_length=3, max_length=150)
    address_line2: str | None = Field(default=None, max_length=150)
    city: str = Field(min_length=2, max_length=100)
    state: str = Field(min_length=2, max_length=100)
    postal_code: str = Field(min_length=3, max_length=15)
    country: str = Field(min_length=2, max_length=100)


class CampusCreate(BaseModel):
    """Represent CampusCreate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=150)
    code: str = Field(min_length=2, max_length=20)
    description: str | None = Field(default=None, max_length=500)
    address: CampusAddress
    contact_email: str | None = Field(
        default=None,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    contact_phone: str | None = Field(
        default=None,
        max_length=20,
        pattern=r"^\+?[0-9()\-\s]{7,20}$",
    )

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Perform the normalize name operation."""
        normalized = value.strip()

        if len(normalized) < 2:
            raise ValueError(
                "Campus name must contain at least 2 non-whitespace characters."
            )

        return normalized

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        """Perform the normalize code operation."""
        normalized = value.strip().upper()

        if not normalized.replace("-", "").replace("_", "").isalnum():
            raise ValueError(
                "Campus code must contain only letters, numbers, hyphens or underscores."
            )

        return normalized


class CampusUpdate(BaseModel):
    """Represent CampusUpdate data and behavior."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=150)
    code: str | None = Field(default=None, min_length=2, max_length=20)
    description: str | None = Field(default=None, max_length=500)
    address: CampusAddress | None = None
    contact_email: str | None = Field(
        default=None,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    contact_phone: str | None = Field(
        default=None,
        max_length=20,
        pattern=r"^\+?[0-9()\-\s]{7,20}$",
    )
    is_active: bool | None = None

    @field_validator("name", "code", "address", "is_active", mode="before")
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
                "Campus name must contain at least 2 non-whitespace characters."
            )

        return normalized

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        """Perform the normalize code operation."""
        normalized = value.strip().upper()

        if not normalized.replace("-", "").replace("_", "").isalnum():
            raise ValueError(
                "Campus code must contain only letters, numbers, hyphens or underscores."
            )

        return normalized

    @model_validator(mode="after")
    def validate_non_empty_update(self):
        """Validate non empty update."""
        if not self.model_fields_set:
            raise ValueError("At least one campus field must be provided.")
        return self


class CampusResponse(BaseModel):
    """Represent CampusResponse data and behavior."""

    id: str
    name: str
    code: str
    description: str | None = None
    address: CampusAddress
    contact_email: str | None = None
    contact_phone: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
