"""Provide test queue entry schemas functionality and tests."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.modules.queues.entry_schemas import (
    QueueEntryResponse,
    QueueEntryStatus,
    PredictionSource,
    QueueStatusResponse,
)


def test_valid_queue_entry_response():
    """Verify valid queue entry response."""
    entry = QueueEntryResponse(
        id="entry-123",
        queue_id="queue-123",
        token_number=5,
        status=QueueEntryStatus.WAITING,
        estimated_wait_minutes=20,
        joined_at=datetime.now(timezone.utc),
    )

    assert entry.token_number == 5
    assert entry.status == QueueEntryStatus.WAITING
    assert entry.prediction_source == PredictionSource.FALLBACK


def test_queue_entry_rejects_invalid_token():
    """Verify queue entry rejects invalid token."""
    with pytest.raises(ValidationError):
        QueueEntryResponse(
            id="entry-123",
            queue_id="queue-123",
            token_number=0,
            status="WAITING",
            estimated_wait_minutes=10,
            joined_at=datetime.now(timezone.utc),
        )


def test_queue_entry_rejects_negative_wait_time():
    """Verify queue entry rejects negative wait time."""
    with pytest.raises(ValidationError):
        QueueEntryResponse(
            id="entry-123",
            queue_id="queue-123",
            token_number=5,
            status="WAITING",
            estimated_wait_minutes=-1,
            joined_at=datetime.now(timezone.utc),
        )


@pytest.mark.parametrize(
    "status",
    ["WAITING", "SERVING", "COMPLETED", "CANCELLED"],
)
def test_all_queue_entry_statuses_are_valid(status):
    """Verify all queue entry statuses are valid."""
    assert QueueEntryStatus(status).value == status


def test_valid_queue_status_response():
    """Verify valid queue status response."""
    result = QueueStatusResponse(
        queue_id="queue-123",
        waiting_count=4,
        serving_token_number=5,
        estimated_wait_minutes=40,
        is_paused=False,
        is_active=True,
    )

    assert result.waiting_count == 4
    assert result.serving_token_number == 5
    assert result.prediction_source == PredictionSource.FALLBACK


def test_queue_status_allows_no_currently_serving_token():
    """Verify queue status allows no currently serving token."""
    result = QueueStatusResponse(
        queue_id="queue-123",
        waiting_count=0,
        serving_token_number=None,
        estimated_wait_minutes=0,
        is_paused=False,
        is_active=True,
    )

    assert result.serving_token_number is None


def test_queue_status_rejects_negative_waiting_count():
    """Verify queue status rejects negative waiting count."""
    with pytest.raises(ValidationError):
        QueueStatusResponse(
            queue_id="queue-123",
            waiting_count=-1,
            serving_token_number=None,
            estimated_wait_minutes=0,
            is_paused=False,
            is_active=True,
        )
