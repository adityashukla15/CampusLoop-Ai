"""Provide test observability functionality and tests."""

import asyncio
import io
import json
import logging
import re
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.logging_config import configure_logging
from app.core.observability import (
    ProcessMetrics,
    process_metrics,
    request_id_context,
)
from app.core.security_middleware import RequestSizeLimitMiddleware
from app.main import app


client = TestClient(app, raise_server_exceptions=False)


def test_requests_receive_generated_correlation_ids_and_record_aggregate_metrics():
    """Verify requests receive generated correlation ids and record aggregate metrics."""
    response = client.get(
        "/api/v1/health",
        headers={"X-Request-ID": "caller-controlled-value"},
    )

    request_id = response.headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{32}", request_id)
    assert request_id != "caller-controlled-value"

    metrics = client.get("/api/v1/metrics").json()
    assert metrics["http_requests"]["GET"]["200"] >= 1
    assert metrics["http_latency"]["GET"]["count"] >= 1
    assert "path" not in str(metrics).lower()
    assert "request_id" not in str(metrics).lower()


def test_request_correlation_id_is_in_structured_logs(monkeypatch):
    """Verify request correlation id is in structured logs."""
    stream = io.StringIO()
    monkeypatch.setattr("app.core.logging_config.sys.stderr", stream)
    configure_logging(app_env="production", log_level="INFO")
    context_token = request_id_context.set("safe-correlation-id")
    try:
        logging.getLogger("observability.test").info("Correlated event")
    finally:
        request_id_context.reset(context_token)

    payload = json.loads(stream.getvalue())
    assert payload["request_id"] == "safe-correlation-id"


def test_readiness_records_postgres_dependency_state(monkeypatch):
    """Verify readiness records postgres dependency state."""
    monkeypatch.setattr(settings, "POSTGRES_READY_CHECK_ENABLED", True)
    with patch(
        "app.api.v1.health.check_database_connection",
        new=AsyncMock(return_value=None),
    ):
        ready = client.get("/api/v1/ready")

    assert ready.status_code == 200
    metrics = client.get("/api/v1/metrics").json()
    assert metrics["dependency_checks"]["postgres"] == "healthy"


def test_readiness_records_failure_without_exposing_database_details(monkeypatch):
    """Verify readiness records failure without exposing database details."""
    monkeypatch.setattr(settings, "POSTGRES_READY_CHECK_ENABLED", True)
    with patch(
        "app.api.v1.health.check_database_connection",
        new=AsyncMock(
            side_effect=RuntimeError("private project and credential details"),
        ),
    ):
        unavailable = client.get("/api/v1/ready")

    assert unavailable.status_code == 503
    metrics_response = client.get("/api/v1/metrics")
    assert metrics_response.status_code == 200
    assert metrics_response.json()["dependency_checks"]["postgres"] == ("unavailable")
    assert "private project" not in metrics_response.text


def test_ml_prediction_metrics_are_aggregate_only():
    """Verify ml prediction metrics are aggregate only."""
    before = process_metrics.snapshot()["ml_predictions"].copy()

    process_metrics.record_ml_prediction("ml")
    process_metrics.record_ml_prediction("fallback")

    after = process_metrics.snapshot()["ml_predictions"]
    assert after["ml"] == before.get("ml", 0) + 1
    assert after["fallback"] == before.get("fallback", 0) + 1


def test_api_responses_include_security_headers():
    """Verify api responses include security headers."""
    response = client.get("/api/v1/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "geolocation=()" in response.headers["permissions-policy"]


def test_api_rejects_declared_request_bodies_over_the_limit():
    """Verify api rejects declared request bodies over the limit."""
    response = client.post(
        "/api/v1/auth/verify",
        content=b"x",
        headers={"Content-Length": str(10 * 1024 * 1024 + 1)},
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "REQUEST_TOO_LARGE"


def test_http_metric_labels_remain_bounded_for_unusual_methods_and_statuses():
    """Verify http metric labels remain bounded for unusual methods and statuses."""
    metrics = ProcessMetrics()

    metrics.record_request("CUSTOM-" + ("x" * 1000), 9999, 0.1)

    snapshot = metrics.snapshot()
    assert snapshot["http_requests"] == {"OTHER": {"0": 1}}
    assert snapshot["http_latency"]["OTHER"]["count"] == 1


def test_worker_heartbeat_and_batch_metrics_are_bounded():
    """Verify worker heartbeat and batch metrics are bounded."""
    metrics = ProcessMetrics()

    metrics.record_worker_heartbeat(healthy=True, timestamp_seconds=123.4567)
    metrics.record_worker_batch("completed")
    metrics.record_worker_batch("failed")

    snapshot = metrics.snapshot()
    assert snapshot["worker"]["heartbeat"]["status"] == "healthy"
    assert snapshot["worker"]["heartbeat"]["last_seen_unix"] == 123.457
    assert snapshot["worker"]["batches"] == {"completed": 1, "failed": 1}


def test_chunked_request_body_is_rejected_at_stream_limit():
    """Verify chunked request body is rejected at stream limit."""
    async def exercise():
        """Perform the exercise operation."""

        async def inner_app(_scope, receive, send):
            """Perform the app operation."""
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                if not message.get("more_body", False):
                    break
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"text/plain")],
                }
            )
            await send({"type": "http.response.body", "body": b"unexpected"})

        middleware = RequestSizeLimitMiddleware(inner_app, max_body_bytes=16)
        chunks = iter(
            [
                {"type": "http.request", "body": b"x" * 10, "more_body": True},
                {"type": "http.request", "body": b"y" * 10, "more_body": False},
            ]
        )
        received = []

        async def receive():
            """Perform the receive operation."""
            return next(chunks)

        async def send(message):
            """Perform the send operation."""
            received.append(message)

        await middleware(
            {"type": "http", "headers": [], "method": "POST", "path": "/upload"},
            receive,
            send,
        )

        return received

    received = asyncio.run(exercise())
    assert received[0]["type"] == "http.response.start"
    assert received[0]["status"] == 413
