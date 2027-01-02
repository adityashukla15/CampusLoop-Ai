"""PostgreSQL notification outbox worker using provider adapters."""

import asyncio
import json
import logging
import signal
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select, update

from app.core.config import settings
from app.core.device_tokens import DeviceTokenEncryptionError, decrypt_device_token
from app.core.observability import process_metrics
from app.database.session import get_async_session_factory, get_configured_database_url
from app.models.audit import NotificationDelivery
from app.models.notifications import (
    DeviceProvider,
    Notification,
    NotificationOutbox,
    NotificationPreferences,
    UserDevice,
)
from app.modules.notifications.providers import (
    NotificationProvider,
    ProviderError,
    configured_notification_providers,
)


logger = logging.getLogger(__name__)
BatchProcessor = Callable[[int], dict[str, int]]


class _CallableFCMProvider:
    """Represent CallableFCMProvider data and behavior."""

    def __init__(self, callback: Callable[..., dict[str, str]]) -> None:
        self.callback = callback

    def send(
        self,
        subscription: Mapping[str, Any],
        title: str,
        body: str,
        data: Mapping[str, Any],
    ) -> Mapping[str, str | None]:
        """Perform the send operation."""
        token = subscription.get("token")
        if not isinstance(token, str):
            raise ProviderError("FCM_TOKEN_INVALID", retryable=False)
        try:
            return self.callback(token, title, body, dict(data))
        except Exception as exc:  # pylint: disable=broad-exception-caught
            code = getattr(exc, "code", "")
            normalized = str(getattr(code, "value", code)).upper().replace("-", "_")
            if "UNREGISTERED" in normalized or "NOT_REGISTERED" in normalized:
                raise ProviderError(
                    "FCM_SUBSCRIPTION_EXPIRED",
                    retryable=False,
                    invalid_subscription=True,
                ) from exc
            raise ProviderError(
                normalized[:100] if normalized else "FCM_DELIVERY_FAILED"
            ) from exc


def _read_device_subscription(device: UserDevice) -> dict[str, Any]:
    """Perform the read device subscription operation."""
    if device.provider == DeviceProvider.WEB_PUSH.value:
        if not device.encrypted_subscription:
            raise ProviderError(
                "WEB_PUSH_SUBSCRIPTION_MISSING",
                retryable=False,
                invalid_subscription=True,
            )
        try:
            subscription = json.loads(
                decrypt_device_token(device.encrypted_subscription)
            )
        except (DeviceTokenEncryptionError, json.JSONDecodeError) as exc:
            raise ProviderError("WEB_PUSH_SUBSCRIPTION_UNREADABLE") from exc
        if not isinstance(subscription, dict):
            raise ProviderError(
                "WEB_PUSH_SUBSCRIPTION_INVALID",
                retryable=False,
                invalid_subscription=True,
            )
        return subscription

    if not device.encrypted_token:
        raise ProviderError(
            "FCM_TOKEN_MISSING",
            retryable=False,
            invalid_subscription=True,
        )
    try:
        token = decrypt_device_token(device.encrypted_token)
    except DeviceTokenEncryptionError as exc:
        raise ProviderError("FCM_TOKEN_UNREADABLE") from exc
    return {"token": token}


def _retry_delay(attempt: int) -> int:
    """Perform the retry delay operation."""
    return min(
        settings.NOTIFICATION_OUTBOX_MAX_BACKOFF_SECONDS,
        settings.NOTIFICATION_OUTBOX_BASE_BACKOFF_SECONDS * (2 ** max(0, attempt - 1)),
    )


async def recover_stale_postgres_claims() -> int:
    """Return stale PROCESSING leases to retryable PENDING state."""
    database_url = get_configured_database_url(settings)
    if not database_url:
        raise RuntimeError("A PostgreSQL database URL is not configured.")

    factory = get_async_session_factory(database_url)
    stale_before = datetime.now(timezone.utc) - timedelta(
        seconds=settings.NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS
    )
    async with factory() as db:
        result = await db.execute(
            update(NotificationOutbox)
            .where(
                NotificationOutbox.status == "PROCESSING",
                NotificationOutbox.claimed_at.is_not(None),
                NotificationOutbox.claimed_at <= stale_before,
            )
            .values(
                status="PENDING",
                claimed_at=None,
                claimed_by=None,
                fence_token=NotificationOutbox.fence_token + 1,
                last_error_code="STALE_CLAIM_RECOVERED",
                next_attempt_at=datetime.now(timezone.utc),
            )
        )
        await db.commit()
        return int(result.rowcount or 0)


async def process_postgres_notification_outbox(
    batch_size: int,
    provider: Callable[[str, str, str, dict[str, Any]], dict[str, str]] | None = None,
    providers: dict[str, NotificationProvider] | None = None,
) -> dict[str, int]:
    """Claim and process a bounded batch under PostgreSQL row locks."""
    counts = {
        "processed": 0,
        "sent": 0,
        "suppressed": 0,
        "retried": 0,
        "failed": 0,
        "skipped": 0,
    }
    active_providers = (
        dict(providers)
        if providers is not None
        else configured_notification_providers(settings)
    )
    if provider is not None:
        active_providers[DeviceProvider.FCM.value] = _CallableFCMProvider(provider)
    if not active_providers:
        counts["skipped"] = 1
        return counts
    if not 1 <= batch_size <= settings.NOTIFICATION_OUTBOX_BATCH_SIZE:
        raise ValueError("Outbox batch size is outside the configured range.")

    database_url = get_configured_database_url(settings)
    if not database_url:
        raise RuntimeError("A PostgreSQL database URL is not configured.")

    factory = get_async_session_factory(database_url)
    now = datetime.now(timezone.utc)
    worker_id = str(uuid4())

    async with factory() as db:
        stale_before = now - timedelta(
            seconds=settings.NOTIFICATION_OUTBOX_STALE_AFTER_SECONDS
        )
        await db.execute(
            update(NotificationOutbox)
            .where(
                NotificationOutbox.status == "PROCESSING",
                NotificationOutbox.claimed_at.is_not(None),
                NotificationOutbox.claimed_at <= stale_before,
            )
            .values(
                status="PENDING",
                claimed_at=None,
                claimed_by=None,
                fence_token=NotificationOutbox.fence_token + 1,
                last_error_code="STALE_CLAIM_RECOVERED",
                next_attempt_at=now,
            )
        )
        result = await db.execute(
            select(NotificationOutbox)
            .where(
                NotificationOutbox.status.in_(["PENDING", "RETRY"]),
                NotificationOutbox.next_attempt_at <= now,
                NotificationOutbox.claimed_at.is_(None),
            )
            .order_by(NotificationOutbox.next_attempt_at.asc())
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        outbox_rows = result.scalars().all()

        for outbox in outbox_rows:
            counts["processed"] += 1
            outbox.attempts += 1
            outbox.status = "PROCESSING"
            outbox.claimed_at = now
            outbox.claimed_by = worker_id
            outbox.fence_token += 1

            notification = await db.get(Notification, outbox.notification_id)
            if notification is None:
                outbox.status = "FAILED"
                outbox.last_error_code = "NOTIFICATION_NOT_FOUND"
                counts["failed"] += 1
                outbox.claimed_at = None
                outbox.claimed_by = None
                continue

            preference_result = await db.execute(
                select(NotificationPreferences).where(
                    NotificationPreferences.user_id == notification.user_id
                )
            )
            preferences = preference_result.scalar_one_or_none()
            enabled_types = preferences.enabled_types if preferences else {}
            if (
                preferences is not None and not preferences.push_enabled
            ) or not enabled_types.get(notification.type.value, True):
                outbox.status = "SUPPRESSED"
                outbox.last_error_code = None
                counts["suppressed"] += 1
                outbox.claimed_at = None
                outbox.claimed_by = None
                continue

            device_result = await db.execute(
                select(UserDevice).where(
                    UserDevice.user_id == notification.user_id,
                    UserDevice.is_active.is_(True),
                )
            )
            devices = device_result.scalars().all()
            if not devices:
                outbox.status = "SUPPRESSED"
                outbox.last_error_code = "NO_ACTIVE_DEVICE"
                counts["suppressed"] += 1
                outbox.claimed_at = None
                outbox.claimed_by = None
                continue

            prior_success_result = await db.execute(
                select(NotificationDelivery.device_id).where(
                    NotificationDelivery.outbox_id == outbox.id,
                    NotificationDelivery.status == "SENT",
                )
            )
            delivered_ids = set(prior_success_result.scalars().all())
            sent_any = bool(delivered_ids)
            retryable_failure = False
            retry_error_code = None
            permanent_error_code = None

            for device in devices:
                if device.id in delivered_ids:
                    continue
                provider_name = device.provider or DeviceProvider.FCM.value
                selected_provider = active_providers.get(provider_name)
                delivery_status = "FAILED"
                provider_status = None
                message_id = None
                failure: ProviderError | None = None

                if selected_provider is None:
                    failure = ProviderError("PUSH_PROVIDER_NOT_CONFIGURED")
                else:
                    try:
                        subscription = _read_device_subscription(device)
                        response = selected_provider.send(
                            subscription,
                            notification.title,
                            notification.body,
                            notification.data,
                        )
                        provider_status = (
                            str(response.get("status", "")).strip().lower()[:100]
                            or None
                        )
                        if provider_status != "sent":
                            failure = ProviderError(
                                str(
                                    response.get("error_code")
                                    or "PROVIDER_DELIVERY_NOT_CONFIRMED"
                                ).upper()[:100]
                            )
                        else:
                            delivery_status = "SENT"
                            message_id = response.get("provider_message_id")
                            sent_any = True
                    except ProviderError as exc:
                        failure = exc
                    except Exception as exc:  # pylint: disable=broad-exception-caught
                        logger.warning(
                            "Notification provider adapter failed provider=%s error_type=%s.",
                            provider_name,
                            type(exc).__name__,
                        )
                        failure = ProviderError("PROVIDER_DELIVERY_FAILED")

                error_code = failure.code if failure else None
                if failure is not None:
                    retryable_failure = retryable_failure or failure.retryable
                    if failure.retryable and retry_error_code is None:
                        retry_error_code = failure.code
                    if not failure.retryable and permanent_error_code is None:
                        permanent_error_code = failure.code
                    if failure.invalid_subscription:
                        device.is_active = False

                db.add(
                    NotificationDelivery(
                        outbox_id=outbox.id,
                        device_id=device.id,
                        status=delivery_status,
                        provider=provider_name,
                        provider_status=provider_status,
                        provider_message_id=message_id,
                        error_code=error_code,
                        attempted_at=now,
                        sent_at=now if delivery_status == "SENT" else None,
                    )
                )

            if sent_any and outbox.sent_at is None:
                outbox.sent_at = now
            if retryable_failure and outbox.attempts < outbox.max_attempts:
                outbox.status = "RETRY"
                outbox.last_error_code = retry_error_code or "DEVICE_DELIVERY_FAILED"
                outbox.next_attempt_at = now + timedelta(
                    seconds=_retry_delay(outbox.attempts)
                )
                counts["retried"] += 1
            elif retryable_failure:
                outbox.status = "FAILED"
                outbox.last_error_code = "MAX_ATTEMPTS_EXCEEDED"
                counts["failed"] += 1
            elif sent_any:
                outbox.status = "SENT"
                outbox.last_error_code = None
                counts["sent"] += 1
            else:
                outbox.status = "FAILED"
                outbox.last_error_code = (
                    permanent_error_code or "DEVICE_DELIVERY_FAILED"
                )
                counts["failed"] += 1
            outbox.claimed_at = None
            outbox.claimed_by = None

        await db.commit()
    return counts


def run_worker(
    stop_event: threading.Event,
    *,
    process_batch: BatchProcessor | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    """Run bounded outbox batches until a graceful stop is requested."""
    if not configured_notification_providers(settings):
        if settings.WEB_PUSH_ENABLED:
            logger.error(
                "Web Push is enabled but worker signing configuration is incomplete."
            )
        logger.warning("No notification provider is configured; outbox worker is idle.")
        stop_event.wait()
        logger.info("Notification outbox worker stopped.")
        return

    processor = process_batch
    if processor is None:
        database_url = get_configured_database_url(settings)
        if not database_url:
            raise RuntimeError(
                "DATABASE_URL is required when the notification worker is enabled."
            )

        def postgres_processor(size: int) -> dict[str, int]:
            """Perform the postgres processor operation."""
            return asyncio.run(process_postgres_notification_outbox(size))

        processor = postgres_processor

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
        process_metrics.record_worker_heartbeat(
            healthy=True,
            timestamp_seconds=time.time(),
        )
        try:
            result = processor(size)
            process_metrics.record_worker_batch("completed")
            metrics = {
                "batch_size": size,
                "duration_seconds": round(time.monotonic() - batch_started_at, 6),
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
                extra={"metrics": metrics},
            )
            wait_seconds = (
                0
                if result.get("processed", 0) >= size and result.get("skipped", 0) == 0
                else interval
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            process_metrics.record_worker_heartbeat(
                healthy=False,
                timestamp_seconds=time.time(),
            )
            process_metrics.record_worker_batch("failed")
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
    """Perform the main operation."""
    stop_event = threading.Event()

    def request_shutdown(signum: int, _frame: Any) -> None:
        """Perform the request shutdown operation."""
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
