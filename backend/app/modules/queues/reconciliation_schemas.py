"""Provide reconciliation schemas application functionality."""

from pydantic import BaseModel, ConfigDict


class QueueCounterReconciliationRequest(BaseModel):
    """Represent QueueCounterReconciliationRequest data and behavior."""

    model_config = ConfigDict(extra="forbid")

    apply: bool = False


class QueueCounterReconciliationResponse(BaseModel):
    """Represent QueueCounterReconciliationResponse data and behavior."""

    queue_id: str
    stored_active_count: int | None
    actual_active_count: int | None
    stored_last_token_number: int | None
    highest_token_number: int | None
    scanned_entries: int
    scan_limit: int
    complete: bool
    needs_repair: bool | None
    repaired: bool
