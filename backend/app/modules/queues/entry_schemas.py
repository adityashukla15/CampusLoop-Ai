from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class QueueEntryStatus(str, Enum):
    WAITING = "WAITING"
    SERVING = "SERVING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class QueueEntryResponse(BaseModel):
    id: str
    queue_id: str
    token_number: int = Field(ge=1)
    status: QueueEntryStatus
    estimated_wait_minutes: int = Field(ge=0)
    joined_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    service_duration_seconds: int | None = Field(default=None, ge=0)


class QueueStatusResponse(BaseModel):
    queue_id: str
    waiting_count: int = Field(ge=0)
    serving_token_number: int | None = Field(default=None, ge=1)
    estimated_wait_minutes: int = Field(ge=0)
    is_paused: bool
    is_active: bool
