"""Provide insights schemas application functionality."""

from pydantic import BaseModel, Field


class QueueInsightsResponse(BaseModel):
    """Represent QueueInsightsResponse data and behavior."""

    queue_id: str
    campus_id: str
    period_days: int = Field(ge=1, le=90)
    total_entries: int = Field(ge=0)
    peak_hour_utc: int | None = Field(default=None, ge=0, le=23)
    peak_hour_entries: int = Field(ge=0)
    average_wait_seconds: float | None = Field(default=None, ge=0)
    average_service_seconds: float | None = Field(default=None, ge=0)
    completion_rate_percent: float = Field(ge=0, le=100)
    recommendations: list[str]


class CampusQueueSummary(BaseModel):
    """Represent CampusQueueSummary data and behavior."""

    queue_id: str
    name: str
    total_entries: int = Field(ge=0)
    completed_count: int = Field(ge=0)
    average_wait_seconds: float | None = Field(default=None, ge=0)
    average_service_seconds: float | None = Field(default=None, ge=0)
    completion_rate_percent: float = Field(ge=0, le=100)


class CampusQueueInsightsResponse(BaseModel):
    """Represent CampusQueueInsightsResponse data and behavior."""

    campus_id: str
    period_days: int = Field(ge=1, le=90)
    total_queues: int = Field(ge=0)
    total_entries: int = Field(ge=0)
    busiest_queue_id: str | None = None
    busiest_queue_name: str | None = None
    busiest_queue_entries: int = Field(ge=0)
    peak_hour_utc: int | None = Field(default=None, ge=0, le=23)
    peak_hour_entries: int = Field(ge=0)
    average_wait_seconds: float | None = Field(default=None, ge=0)
    average_service_seconds: float | None = Field(default=None, ge=0)
    completion_rate_percent: float = Field(ge=0, le=100)
    queues: list[CampusQueueSummary]
    recommendations: list[str]
