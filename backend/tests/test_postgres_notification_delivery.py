"""Provide test postgres notification delivery functionality and tests."""

import asyncio
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.device_tokens import encrypt_device_token
from app.models.audit import NotificationDelivery
from app.models.identity import User, UserRole, UserStatus
from app.models.notifications import (
    DevicePlatform,
    Notification,
    NotificationOutbox,
    NotificationPreferences,
    NotificationType,
    UserDevice,
)
from app.workers import notification_outbox_worker as worker


RUN_POSTGRES_TESTS = os.environ.get("RUN_POSTGRES_MODEL_TESTS") == "1"
DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:55435/campusloop_test",
    ),
)
pytestmark = pytest.mark.skipif(
    not RUN_POSTGRES_TESTS,
    reason="Set RUN_POSTGRES_MODEL_TESTS=1 with a disposable PostgreSQL database.",
)


@pytest.fixture(autouse=True)
def enable_fcm(monkeypatch):
    """Perform the enable fcm operation."""
    monkeypatch.setattr(settings, "FCM_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_ENABLED", False)
    monkeypatch.setattr(settings, "DEVICE_SUBSCRIPTION_ENCRYPTION_KEY", None)


@pytest.fixture(name="db_engine")
def _db_engine_fixture():
    """Perform the db engine operation."""
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool, pool_pre_ping=True)
    yield engine
    asyncio.run(engine.dispose())


@pytest.fixture(autouse=True)
def use_test_session_factory(db_engine, monkeypatch):
    """Perform the use test session factory operation."""
    session_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    monkeypatch.setattr(
        worker,
        "get_async_session_factory",
        lambda _database_url: session_factory,
    )


async def _create_outbox_item(
    engine,
    max_attempts=3,
    preferences=None,
    provider="FCM",
):
    """Create outbox item."""
    token = f"synthetic-device-token-{uuid4().hex}"
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        user = User(
            email=f"outbox-{uuid4().hex}@example.com",
            password_hash="unused",
            display_name="Outbox Test",
            role=UserRole.STUDENT,
            status=UserStatus.ACTIVE,
        )
        session.add(user)
        await session.flush()
        notification = Notification(
            user_id=user.id,
            type=NotificationType.SYSTEM,
            title="Outbox test",
            body="Synthetic provider test.",
            event_key=f"test:{uuid4().hex}",
            data={},
        )
        device_values = {
            "user_id": user.id,
            "token_hash": sha256(token.encode()).hexdigest(),
            "platform": DevicePlatform.WEB,
            "provider": provider,
            "is_active": True,
        }
        if provider == "WEB_PUSH":
            endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4().hex}"
            subscription = json.dumps(
                {
                    "endpoint": endpoint,
                    "expirationTime": None,
                    "keys": {"p256dh": "synthetic-p256dh", "auth": "synthetic-auth"},
                }
            )
            device_values.update(
                {
                    "token_hash": sha256(endpoint.encode()).hexdigest(),
                    "encrypted_subscription": encrypt_device_token(
                        subscription, settings
                    ),
                }
            )
        else:
            device_values["encrypted_token"] = encrypt_device_token(token, settings)
        device = UserDevice(
            **device_values,
        )
        session.add_all([notification, device])
        if preferences is not None:
            session.add(
                NotificationPreferences(
                    user_id=user.id,
                    push_enabled=preferences["push_enabled"],
                    enabled_types=preferences["enabled_types"],
                )
            )
        await session.flush()
        outbox = NotificationOutbox(
            notification_id=notification.id,
            status="PENDING",
            attempts=0,
            max_attempts=max_attempts,
            next_attempt_at=datetime(2000, 1, 1, tzinfo=timezone.utc),
        )
        session.add(outbox)
        await session.commit()
        return outbox.id, device.id, token


async def _read_delivery_state(engine, outbox_id, device_id):
    """Perform the read delivery state operation."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        outbox = await session.get(NotificationOutbox, outbox_id)
        device = await session.get(UserDevice, device_id)
        deliveries = (
            (
                await session.execute(
                    select(NotificationDelivery).where(
                        NotificationDelivery.outbox_id == outbox_id
                    )
                )
            )
            .scalars()
            .all()
        )
        return outbox, device, deliveries


def test_unconfirmed_provider_results_retry_then_fail_without_false_success(
    db_engine, monkeypatch
):
    """Verify unconfirmed provider results retry then fail without false success."""
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "local-worker-encryption-key-with-at-least-32-bytes",
    )

    async def exercise():
        """Perform the exercise operation."""
        outbox_id, device_id, expected_token = await _create_outbox_item(
            db_engine,
            max_attempts=2,
        )
        observed_tokens = []

        def provider(token, _title, _body, _data):
            """Perform the provider operation."""
            observed_tokens.append(token)
            return {"status": "accepted", "provider_message_id": "not-confirmed"}

        first_result = await worker.process_postgres_notification_outbox(1, provider)
        first_state = await _read_delivery_state(db_engine, outbox_id, device_id)
        assert first_result["retried"] == 1
        assert first_state[0].status == "RETRY"
        assert first_state[0].sent_at is None
        assert first_state[1].is_active is True

        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            outbox = await session.get(NotificationOutbox, outbox_id)
            outbox.next_attempt_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
            await session.commit()

        second_result = await worker.process_postgres_notification_outbox(1, provider)
        second_state = await _read_delivery_state(db_engine, outbox_id, device_id)
        assert second_result["failed"] == 1
        assert second_state[0].status == "FAILED"
        assert second_state[0].sent_at is None
        assert second_state[1].is_active is True
        assert all(item.status == "FAILED" for item in second_state[2])
        assert observed_tokens == [expected_token, expected_token]

    asyncio.run(exercise())


def test_worker_marks_sent_only_after_explicit_provider_success(db_engine, monkeypatch):
    """Verify worker marks sent only after explicit provider success."""
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "local-worker-encryption-key-with-at-least-32-bytes",
    )

    async def exercise():
        """Perform the exercise operation."""
        outbox_id, device_id, _ = await _create_outbox_item(db_engine)
        result = await worker.process_postgres_notification_outbox(
            1,
            lambda _token, _title, _body, _data: {
                "status": "sent",
                "provider_message_id": "mock-message-id",
            },
        )
        outbox, _, deliveries = await _read_delivery_state(
            db_engine,
            outbox_id,
            device_id,
        )
        assert result["sent"] == 1
        assert outbox.status == "SENT"
        assert outbox.sent_at is not None
        assert [item.status for item in deliveries] == ["SENT"]

    asyncio.run(exercise())


def test_worker_deactivates_recognized_unregistered_tokens(db_engine, monkeypatch):
    """Verify worker deactivates recognized unregistered tokens."""
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "local-worker-encryption-key-with-at-least-32-bytes",
    )

    class ProviderError(Exception):
        """Represent ProviderError data and behavior."""

        code = "messaging/registration-token-not-registered"

    async def exercise():
        """Perform the exercise operation."""
        outbox_id, device_id, _ = await _create_outbox_item(db_engine)

        def provider(_token, _title, _body, _data):
            """Perform the provider operation."""
            raise ProviderError()

        result = await worker.process_postgres_notification_outbox(1, provider)
        outbox, device, deliveries = await _read_delivery_state(
            db_engine,
            outbox_id,
            device_id,
        )
        assert result["failed"] == 1
        assert outbox.status == "FAILED"
        assert outbox.sent_at is None
        assert device.is_active is False
        assert deliveries[0].error_code == "FCM_SUBSCRIPTION_EXPIRED"

    asyncio.run(exercise())


def test_worker_retries_when_provider_is_unavailable(db_engine, monkeypatch, caplog):
    """Verify worker retries when provider is unavailable."""
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "local-worker-encryption-key-with-at-least-32-bytes",
    )
    monkeypatch.setattr(
        "app.core.firebase.get_firebase_app",
        lambda: (_ for _ in ()).throw(RuntimeError("Mock provider unavailable.")),
    )

    async def exercise():
        """Perform the exercise operation."""
        outbox_id, device_id, _ = await _create_outbox_item(db_engine)
        result = await worker.process_postgres_notification_outbox(1)
        outbox, _, deliveries = await _read_delivery_state(
            db_engine,
            outbox_id,
            device_id,
        )
        assert result["retried"] == 1
        assert outbox.status == "RETRY"
        assert outbox.sent_at is None
        assert outbox.last_error_code == "FCM_PROVIDER_UNAVAILABLE"
        assert len(deliveries) == 1
        assert deliveries[0].error_code == "FCM_PROVIDER_UNAVAILABLE"
        assert "synthetic-device-token" not in caplog.text

    asyncio.run(exercise())


def test_worker_delivers_web_push_subscription_through_provider_adapter(
    db_engine,
    monkeypatch,
):
    """Verify worker delivers web push subscription through provider adapter."""
    encryption_key = "synthetic-web-push-worker-key-at-least-32-bytes"
    monkeypatch.setattr(settings, "DEVICE_SUBSCRIPTION_ENCRYPTION_KEY", encryption_key)
    monkeypatch.setattr(settings, "WEB_PUSH_ENABLED", True)
    monkeypatch.setattr(settings, "WEB_PUSH_PUBLIC_KEY", "synthetic-vapid-public")
    monkeypatch.setattr(settings, "WEB_PUSH_PRIVATE_KEY", "synthetic-vapid-private")
    monkeypatch.setattr(settings, "WEB_PUSH_SUBJECT", "mailto:test@example.invalid")

    class MockWebPushProvider:
        """Represent MockWebPushProvider data and behavior."""

        def __init__(self):
            self.subscriptions = []

        def send(self, subscription, title, body, data):
            """Perform the send operation."""
            self.subscriptions.append((subscription, title, body, data))
            return {"status": "sent", "provider_message_id": None}

    async def exercise():
        """Perform the exercise operation."""
        outbox_id, device_id, _ = await _create_outbox_item(
            db_engine,
            provider="WEB_PUSH",
        )
        mock_provider = MockWebPushProvider()
        result = await worker.process_postgres_notification_outbox(
            1,
            providers={"WEB_PUSH": mock_provider},
        )
        outbox, _, deliveries = await _read_delivery_state(
            db_engine,
            outbox_id,
            device_id,
        )
        assert result["sent"] == 1
        assert outbox.status == "SENT"
        assert len(mock_provider.subscriptions) == 1
        subscription, title, body, data = mock_provider.subscriptions[0]
        assert subscription["endpoint"].startswith("https://fcm.googleapis.com/")
        assert title == "Outbox test"
        assert body == "Synthetic provider test."
        assert data == {}
        assert deliveries[0].provider == "WEB_PUSH"
        assert deliveries[0].status == "SENT"

    asyncio.run(exercise())


def test_expired_web_push_subscription_is_deactivated_without_retry(
    db_engine,
    monkeypatch,
):
    """Verify expired web push subscription is deactivated without retry."""
    monkeypatch.setattr(
        settings,
        "DEVICE_SUBSCRIPTION_ENCRYPTION_KEY",
        "synthetic-web-push-worker-key-at-least-32-bytes",
    )

    class ExpiredProvider:
        """Represent ExpiredProvider data and behavior."""

        def send(self, *_args):
            """Perform the send operation."""
            raise worker.ProviderError(
                "WEB_PUSH_SUBSCRIPTION_EXPIRED",
                retryable=False,
                invalid_subscription=True,
            )

    async def exercise():
        """Perform the exercise operation."""
        outbox_id, device_id, _ = await _create_outbox_item(
            db_engine,
            provider="WEB_PUSH",
        )
        result = await worker.process_postgres_notification_outbox(
            1,
            providers={"WEB_PUSH": ExpiredProvider()},
        )
        outbox, device, deliveries = await _read_delivery_state(
            db_engine,
            outbox_id,
            device_id,
        )
        assert result["failed"] == 1
        assert outbox.status == "FAILED"
        assert device.is_active is False
        assert deliveries[0].error_code == "WEB_PUSH_SUBSCRIPTION_EXPIRED"

    asyncio.run(exercise())


def test_partial_delivery_retries_only_devices_without_prior_success(
    db_engine,
    monkeypatch,
):
    """Verify partial delivery retries only devices without prior success."""
    encryption_key = "synthetic-partial-delivery-key-at-least-32-bytes"
    monkeypatch.setattr(settings, "FCM_DEVICE_TOKEN_ENCRYPTION_KEY", encryption_key)

    async def exercise():
        """Perform the exercise operation."""
        outbox_id, device_a_id, token_a = await _create_outbox_item(db_engine)
        token_b = f"synthetic-device-token-b-{uuid4().hex}"
        token_c = f"synthetic-device-token-c-{uuid4().hex}"
        factory = async_sessionmaker(db_engine, expire_on_commit=False)
        async with factory() as session:
            device_a = await session.get(UserDevice, device_a_id)
            device_b = UserDevice(
                user_id=device_a.user_id,
                token_hash=sha256(token_b.encode()).hexdigest(),
                encrypted_token=encrypt_device_token(token_b, settings),
                provider="FCM",
                platform=DevicePlatform.WEB,
                is_active=True,
            )
            device_c = UserDevice(
                user_id=device_a.user_id,
                token_hash=sha256(token_c.encode()).hexdigest(),
                provider="WEB_PUSH",
                platform=DevicePlatform.WEB,
                is_active=True,
            )
            session.add_all(
                [
                    device_b,
                    device_c,
                ]
            )
            await session.flush()
            device_b_id, device_c_id = device_b.id, device_c.id
            await session.commit()

        calls = {token_a: 0, token_b: 0}

        class PartialProvider:
            """Represent PartialProvider data and behavior."""

            def send(self, subscription, _title, _body, _data):
                """Perform the send operation."""
                token = subscription["token"]
                calls[token] += 1
                if token == token_b and calls[token] == 1:
                    raise worker.ProviderError("SYNTHETIC_TEMPORARY_FAILURE")
                return {"status": "sent", "provider_message_id": None}

        provider = PartialProvider()
        first = await worker.process_postgres_notification_outbox(
            1,
            providers={"FCM": provider},
        )
        outbox, _, deliveries = await _read_delivery_state(
            db_engine,
            outbox_id,
            device_a_id,
        )
        assert first["retried"] == 1
        assert outbox.status == "RETRY"
        assert outbox.sent_at is not None
        assert len(deliveries) == 3
        assert sum(item.status == "SENT" for item in deliveries) == 1
        assert (
            sum(
                item.error_code == "PUSH_PROVIDER_NOT_CONFIGURED" for item in deliveries
            )
            == 1
        )

        async with factory() as session:
            outbox = await session.get(NotificationOutbox, outbox_id)
            outbox.next_attempt_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
            await session.commit()

        second = await worker.process_postgres_notification_outbox(
            1,
            providers={"FCM": provider},
        )
        outbox, _, deliveries = await _read_delivery_state(
            db_engine,
            outbox_id,
            device_a_id,
        )
        assert second["retried"] == 1
        assert outbox.status == "RETRY"
        assert outbox.sent_at is not None
        assert calls == {token_a: 1, token_b: 2}
        statuses_by_device = {}
        for delivery in deliveries:
            statuses_by_device.setdefault(delivery.device_id, []).append(
                delivery.status
            )
        assert sorted(statuses_by_device[device_a_id]) == ["SENT"]
        assert sorted(statuses_by_device[device_b_id]) == ["FAILED", "SENT"]
        assert sorted(statuses_by_device[device_c_id]) == ["FAILED", "FAILED"]
        assert len(deliveries) == 5

    asyncio.run(exercise())


def test_concurrent_workers_claim_an_outbox_row_only_once(db_engine, monkeypatch):
    """Verify concurrent workers claim an outbox row only once."""
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "local-worker-encryption-key-with-at-least-32-bytes",
    )
    calls = []
    calls_lock = threading.Lock()

    def provider(_token, _title, _body, _data):
        """Perform the provider operation."""
        with calls_lock:
            calls.append("called")
        time.sleep(0.25)
        return {"status": "sent"}

    async def create_job():
        """Create job."""
        return await _create_outbox_item(db_engine)

    outbox_id, device_id, _ = asyncio.run(create_job())

    def run_batch():
        """Perform the run batch operation."""
        return asyncio.run(worker.process_postgres_notification_outbox(1, provider))

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _index: run_batch(), range(2)))

    assert sum(result["processed"] for result in results) == 1
    assert sum(result["sent"] for result in results) == 1
    assert calls == ["called"]
    outbox, _, deliveries = asyncio.run(
        _read_delivery_state(db_engine, outbox_id, device_id)
    )
    assert outbox.status == "SENT"
    assert len(deliveries) == 1


def test_worker_suppresses_push_when_user_preferences_disable_it(
    db_engine, monkeypatch
):
    """Verify worker suppresses push when user preferences disable it."""
    monkeypatch.setattr(
        settings,
        "FCM_DEVICE_TOKEN_ENCRYPTION_KEY",
        "local-worker-encryption-key-with-at-least-32-bytes",
    )

    async def exercise():
        """Perform the exercise operation."""
        outbox_id, device_id, _ = await _create_outbox_item(
            db_engine,
            preferences={"push_enabled": False, "enabled_types": {}},
        )

        def unexpected_provider_call(*_args):
            """Perform the unexpected provider call operation."""
            raise AssertionError("Suppressed push must not call the provider.")

        result = await worker.process_postgres_notification_outbox(
            1,
            unexpected_provider_call,
        )
        outbox, _, deliveries = await _read_delivery_state(
            db_engine,
            outbox_id,
            device_id,
        )
        assert result["suppressed"] == 1
        assert outbox.status == "SUPPRESSED"
        assert outbox.sent_at is None
        assert deliveries == []

    asyncio.run(exercise())
