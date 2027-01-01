"""Provide alert schemas application functionality."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.modules.queues.entry_schemas import PredictionSource


class QueueAlertEvaluationResponse(BaseModel):
    """Represent QueueAlertEvaluationResponse data and behavior."""

    queue_id: str
    queue_name: str
    evaluated_at: datetime

    waiting_count: int = Field(ge=0)
    active_count: int = Field(ge=0)
    max_capacity: int | None = Field(default=None, ge=1)
    estimated_wait_minutes: int = Field(ge=0)
    prediction_source: PredictionSource = PredictionSource.FALLBACK
    capacity_utilization_percent: float | None = Field(default=None, ge=0)

    triggered_alerts: list[str]
    recipients_targeted: int = Field(ge=0)
    notifications_processed: int = Field(ge=0)

    historical_average_wait_seconds: float | None = Field(default=None, ge=0)
    historical_recommendations: list[str] = Field(default_factory=list)
