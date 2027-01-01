"""Provide analytics schemas application functionality."""

from datetime import date

from pydantic import BaseModel, Field


class QueueDailyAnalytics(BaseModel):
    """Represent QueueDailyAnalytics data and behavior."""

    date: date
    total_entries: int = Field(ge=0)
    completed_count: int = Field(ge=0)
    cancelled_count: int = Field(ge=0)
    average_wait_seconds: float | None = Field(default=None, ge=0)
    average_service_seconds: float | None = Field(default=None, ge=0)


class QueueAnalyticsResponse(BaseModel):
    """Represent QueueAnalyticsResponse data and behavior."""

    queue_id: str
    campus_id: str
    period_days: int = Field(ge=1, le=90)
    total_entries: int = Field(ge=0)
    completed_count: int = Field(ge=0)
    cancelled_count: int = Field(ge=0)
    waiting_count: int = Field(ge=0)
    serving_count: int = Field(ge=0)
    average_wait_seconds: float | None = Field(default=None, ge=0)
    average_service_seconds: float | None = Field(default=None, ge=0)
    completion_rate_percent: float = Field(ge=0, le=100)
    hourly_distribution: list[int]
    daily_stats: list[QueueDailyAnalytics]
