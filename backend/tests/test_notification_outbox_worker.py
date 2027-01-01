"""Provide test notification outbox worker functionality and tests."""

from threading import Event

import pytest

from app.core.config import settings
from app.workers.notification_outbox_worker import run_worker


@pytest.fixture(autouse=True)
def enable_fcm(monkeypatch):
    """Perform the enable fcm operation."""
    monkeypatch.setattr(settings, "FCM_ENABLED", True)


class StopAfterWait:
    """Represent StopAfterWait data and behavior."""

    def __init__(self):
        self.waited = []

    def is_set(self):
        """Perform the is set operation."""
        return False

    def wait(self, seconds):
        """Perform the wait operation."""
        self.waited.append(seconds)
        return True


def test_worker_processes_batches_until_graceful_stop():
    """Verify worker processes batches until graceful stop."""
    stop_event = Event()
    processed_sizes = []

    def process_batch(batch_size):
        """Process batch."""
        processed_sizes.append(batch_size)
        stop_event.set()
        return {
            "processed": 1,
            "sent": 1,
            "suppressed": 0,
            "retried": 0,
            "failed": 0,
            "skipped": 0,
        }

    run_worker(
        stop_event,
        process_batch=process_batch,
        poll_interval_seconds=2,
        batch_size=3,
    )

    assert processed_sizes == [3]
    assert stop_event.is_set()


def test_worker_drains_full_batches_before_polling():
    """Verify worker drains full batches before polling."""
    stop_event = StopAfterWait()
    responses = iter(
        [
            {"processed": 3},
            {"processed": 0},
        ]
    )
    calls = []

    def process_batch(batch_size):
        """Process batch."""
        calls.append(batch_size)
        return next(responses)

    run_worker(
        stop_event,
        process_batch=process_batch,
        poll_interval_seconds=7,
        batch_size=3,
    )

    assert calls == [3, 3]
    assert stop_event.waited == [7]


def test_worker_backs_off_when_full_batch_was_claimed_elsewhere():
    """Verify worker backs off when full batch was claimed elsewhere."""
    stop_event = StopAfterWait()

    run_worker(
        stop_event,
        process_batch=lambda _size: {
            "processed": 3,
            "skipped": 3,
        },
        poll_interval_seconds=6,
        batch_size=3,
    )

    assert stop_event.waited == [6]


def test_worker_recovers_from_batch_error_and_shuts_down(caplog):
    """Verify worker recovers from batch error and shuts down."""
    stop_event = StopAfterWait()

    def process_batch(_batch_size):
        """Process batch."""
        raise RuntimeError("sensitive exception detail")

    run_worker(
        stop_event,
        process_batch=process_batch,
        poll_interval_seconds=4,
        batch_size=1,
    )

    assert stop_event.waited == [4]
    assert "sensitive exception detail" not in caplog.text
    assert "Notification outbox batch failed (RuntimeError)." in caplog.text
    batch_record = next(
        record
        for record in caplog.records
        if record.message == "Notification outbox batch failed (RuntimeError)."
    )
    assert batch_record.metrics["failed"] == 1
    assert batch_record.metrics["duration_seconds"] >= 0


def test_worker_logs_bounded_batch_outcome_metrics(caplog):
    """Verify worker logs bounded batch outcome metrics."""
    caplog.set_level("INFO", logger="app.workers.notification_outbox_worker")
    stop_event = StopAfterWait()

    run_worker(
        stop_event,
        process_batch=lambda _size: {
            "processed": 2,
            "sent": 1,
            "suppressed": 1,
            "retried": 0,
            "failed": 0,
            "skipped": 0,
        },
        poll_interval_seconds=2,
        batch_size=3,
    )

    batch_record = next(
        record
        for record in caplog.records
        if record.message == "Notification outbox batch completed."
    )
    assert batch_record.metrics["batch_size"] == 3
    assert batch_record.metrics["processed"] == 2
    assert batch_record.metrics["sent"] == 1
    assert batch_record.metrics["suppressed"] == 1
    assert batch_record.metrics["duration_seconds"] >= 0


def test_worker_rejects_invalid_batch_and_poll_configuration():
    """Verify worker rejects invalid batch and poll configuration."""
    stop_event = Event()

    with pytest.raises(ValueError, match="polling interval"):
        run_worker(
            stop_event,
            process_batch=lambda _size: {},
            poll_interval_seconds=0,
        )

    with pytest.raises(ValueError, match="batch size"):
        run_worker(
            stop_event,
            process_batch=lambda _size: {},
            batch_size=settings.NOTIFICATION_OUTBOX_BATCH_SIZE + 1,
        )
