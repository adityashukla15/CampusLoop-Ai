from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.lost_found.enums import ClaimStatus, ReportCategory, ReportStatus, ReportType


def trimmed_text(value: str, field_name: str, max_length: int) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be empty.")
    if len(normalized) > max_length:
        raise ValueError(f"{field_name} is too long.")
    return normalized


class ReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report_type: ReportType
    item_title: str = Field(min_length=1, max_length=150)
    description: str = Field(min_length=1, max_length=2000)
    category: ReportCategory
    location: str = Field(min_length=1, max_length=300)
    lost_found_date: date
    item_characteristics: dict[str, str | int | float | bool] = Field(default_factory=dict)

    @field_validator("item_title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        return trimmed_text(value, "Item title", 150)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        return trimmed_text(value, "Description", 2000)

    @field_validator("location")
    @classmethod
    def normalize_location(cls, value: str) -> str:
        return trimmed_text(value, "Location", 300)

    @field_validator("lost_found_date")
    @classmethod
    def validate_date(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("Lost/found date cannot be in the future.")
        return value


class ReportUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_title: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    category: ReportCategory | None = None
    location: str | None = Field(default=None, min_length=1, max_length=300)
    lost_found_date: date | None = None
    item_characteristics: dict[str, str | int | float | bool] | None = None
    @field_validator(
        "item_title",
        "description",
        "category",
        "location",
        "lost_found_date",
        "item_characteristics",
        mode="before",
    )
    @classmethod
    def reject_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("Update fields cannot be null.")
        return value

    @field_validator("item_title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        return trimmed_text(value, "Item title", 150)

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        return trimmed_text(value, "Description", 2000)

    @field_validator("location")
    @classmethod
    def normalize_location(cls, value: str) -> str:
        return trimmed_text(value, "Location", 300)

    @field_validator("lost_found_date")
    @classmethod
    def validate_date(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("Lost/found date cannot be in the future.")
        return value

    @model_validator(mode="after")
    def validate_non_empty_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one report field must be provided.")
        return self


class PublicImageMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_id: str
    signed_url: str | None = None
    file_size: int = Field(ge=0)
    mime_type: str
    uploaded_at: datetime


class SignedImageMetadata(PublicImageMetadata):
    signed_url: str


class PublicImageListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[SignedImageMetadata]


class ReportResponse(BaseModel):
    id: str
    reporter_uid: str
    campus_id: str
    report_type: ReportType
    item_title: str
    description: str
    category: ReportCategory
    location: str
    lost_found_date: date
    item_characteristics: dict[str, str | int | float | bool] = Field(default_factory=dict)
    images: list[PublicImageMetadata] = Field(default_factory=list)
    status: ReportStatus
    created_at: datetime
    updated_at: datetime


class ClaimCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=1000)
    evidence: dict[str, str | int | float | bool] = Field(default_factory=dict)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        return trimmed_text(value, "Claim message", 1000)


class ClaimReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: ClaimStatus
    review_note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_decision(self):
        if self.decision not in (ClaimStatus.APPROVED, ClaimStatus.REJECTED, ClaimStatus.DISPUTED):
            raise ValueError("Review decision must be APPROVED, REJECTED, or DISPUTED.")
        return self


class ClaimResponse(BaseModel):
    id: str
    report_id: str
    claimant_uid: str
    campus_id: str
    message: str
    evidence: dict[str, str | int | float | bool] = Field(default_factory=dict)
    status: ClaimStatus
    reviewer_uid: str | None = None
    review_note: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class MatchFactor(BaseModel):
    title: float
    description: float
    category: float
    location: float
    date: float


class MatchResponse(BaseModel):
    candidate_report_id: str
    similarity_score: float = Field(ge=0.0, le=1.0)
    confidence_score: float = Field(ge=0.0, le=1.0)
    matching_factors: MatchFactor
    explanation: str
