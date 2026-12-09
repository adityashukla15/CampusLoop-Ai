from pydantic import BaseModel, ConfigDict


class QueueCounterReconciliationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    apply: bool = False


class QueueCounterReconciliationResponse(BaseModel):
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
