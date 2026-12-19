import json
import logging
import re
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.logging_config import configure_logging
from app.core.observability import (
    ProcessMetrics,
    process_metrics,
    request_id_context,
)
from app.main import app


client = TestClient(app, raise_server_exceptions=False)


def test_requests_receive_generated_correlation_ids_and_record_aggregate_metrics():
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
    import io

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


def test_readiness_records_firestore_dependency_state():
    with patch("app.api.v1.health.get_firestore_client"):
        ready = client.get("/api/v1/ready")

    assert ready.status_code == 200
    metrics = client.get("/api/v1/metrics").json()
    assert metrics["dependency_checks"]["firestore"] == "healthy"


def test_readiness_records_failure_without_exposing_provider_details():
    with patch(
        "app.api.v1.health.get_firestore_client",
        side_effect=RuntimeError("private project and credential details"),
    ):
        unavailable = client.get("/api/v1/ready")

    assert unavailable.status_code == 503
    metrics_response = client.get("/api/v1/metrics")
    assert metrics_response.status_code == 200
    assert metrics_response.json()["dependency_checks"]["firestore"] == (
        "unavailable"
    )
    assert "private project" not in metrics_response.text


def test_ml_prediction_metrics_are_aggregate_only():
    before = process_metrics.snapshot()["ml_predictions"].copy()

    process_metrics.record_ml_prediction("ml")
    process_metrics.record_ml_prediction("fallback")

    after = process_metrics.snapshot()["ml_predictions"]
    assert after["ml"] == before.get("ml", 0) + 1
    assert after["fallback"] == before.get("fallback", 0) + 1


def test_api_responses_include_security_headers():
    response = client.get("/api/v1/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "geolocation=()" in response.headers["permissions-policy"]


def test_api_rejects_declared_request_bodies_over_the_limit():
    response = client.post(
        "/api/v1/auth/verify",
        content=b"x",
        headers={"Content-Length": str(10 * 1024 * 1024 + 1)},
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "REQUEST_TOO_LARGE"


def test_http_metric_labels_remain_bounded_for_unusual_methods_and_statuses():
    metrics = ProcessMetrics()

    metrics.record_request("CUSTOM-" + ("x" * 1000), 9999, 0.1)

    snapshot = metrics.snapshot()
    assert snapshot["http_requests"] == {"OTHER": {"0": 1}}
    assert snapshot["http_latency"]["OTHER"]["count"] == 1
