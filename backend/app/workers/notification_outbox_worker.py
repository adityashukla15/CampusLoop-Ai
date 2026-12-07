"""Dedicated process for polling and processing notification outbox jobs."""

import logging
import signal
import threading
import time
from collections.abc import Callable
from typing import Any

from app.core.config import settings
from app.modules.notifications.service import process_notification_outbox


logger = logging.getLogger(__name__)

BatchProcessor = Callable[[int], dict[str, int]]


def run_worker(
    stop_event: threading.Event,
    *,
    process_batch: BatchProcessor | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    """Run bounded outbox batches until a graceful stop is requested."""
    processor = process_batch or process_notification_outbox
    interval = (
        poll_interval_seconds
        if poll_interval_seconds is not None
        else settings.NOTIFICATION_OUTBOX_POLL_INTERVAL_SECONDS
    )
    size = (
        batch_size
        if batch_size is not None
        else settings.NOTIFICATION_OUTBOX_BATCH_SIZE
    )

    if interval < 1:
        raise ValueError("Worker polling interval must be at least one second.")
    if not 1 <= size <= settings.NOTIFICATION_OUTBOX_BATCH_SIZE:
        raise ValueError("Worker batch size exceeds the configured maximum.")

    logger.info(
        "Notification outbox worker started (batch_size=%s, poll_interval_seconds=%s).",
        size,
        interval,
    )

    while not stop_event.is_set():
        batch_started_at = time.monotonic()
        try:
            result = processor(size)
            batch_metrics = {
                "batch_size": size,
                "duration_seconds": round(
                    time.monotonic() - batch_started_at,
                    6,
                ),
                **{
                    key: max(0, int(result.get(key, 0)))
                    for key in (
                        "processed",
                        "sent",
                        "suppressed",
                        "retried",
                        "failed",
                        "skipped",
                    )
                },
            }
            logger.info(
                "Notification outbox batch completed.",
                extra={"metrics": batch_metrics},
            )
            wait_seconds = (
                0
                if (
                    result.get("processed", 0) >= size
                    and result.get("skipped", 0) == 0
                )
                else interval
            )
        except Exception as exc:
            logger.error(
                "Notification outbox batch failed (%s).",
                type(exc).__name__,
                extra={
                    "metrics": {
                        "batch_size": size,
                        "duration_seconds": round(
                            time.monotonic() - batch_started_at,
                            6,
                        ),
                        "failed": 1,
                    }
                },
            )
            wait_seconds = interval

        if wait_seconds == 0:
            continue
        if stop_event.wait(wait_seconds):
            break

    logger.info("Notification outbox worker stopped.")


def main() -> None:
    stop_event = threading.Event()

    def request_shutdown(signum: int, _frame: Any) -> None:
        logger.info(
            "Notification outbox worker received shutdown signal (%s).",
            signum,
        )
        stop_event.set()

    signal.signal(signal.SIGINT, request_shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_shutdown)

    run_worker(stop_event)


if __name__ == "__main__":
    main()
