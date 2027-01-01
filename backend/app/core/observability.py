"""Provide observability application functionality."""

import threading
import time
from collections import Counter, defaultdict
from contextvars import ContextVar
from typing import Any
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send


request_id_context: ContextVar[str | None] = ContextVar(
    "campusloop_request_id",
    default=None,
)


class ProcessMetrics:
    """Bounded, process-local operational counters with no identity labels."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self._request_counts: Counter[tuple[str, int]] = Counter()
        self._request_latency: dict[str, list[float]] = defaultdict(
            lambda: [0.0, 0.0, 0.0]
        )
        self._dependency_checks: dict[str, bool] = {}
        self._ml_predictions: Counter[str] = Counter()
        self._worker_heartbeat: dict[str, Any] = {}
        self._worker_batches: Counter[str] = Counter()

    def record_request(
        self,
        method: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        """Perform the record request operation."""
        normalized_method = (
            method
            if method
            in {
                "GET",
                "HEAD",
                "POST",
                "PUT",
                "DELETE",
                "CONNECT",
                "OPTIONS",
                "TRACE",
                "PATCH",
            }
            else "OTHER"
        )
        normalized_status = status_code if 100 <= status_code <= 599 else 0
        with self._lock:
            self._request_counts[(normalized_method, normalized_status)] += 1
            latency = self._request_latency[normalized_method]
            latency[0] += 1
            latency[1] += duration_seconds
            latency[2] = max(latency[2], duration_seconds)

    def record_dependency_check(self, name: str, healthy: bool) -> None:
        """Perform the record dependency check operation."""
        with self._lock:
            self._dependency_checks[name] = healthy

    def record_ml_prediction(self, source: str) -> None:
        """Perform the record ml prediction operation."""
        if source not in {"ml", "fallback"}:
            raise ValueError("ML prediction source is invalid.")
        with self._lock:
            self._ml_predictions[source] += 1

    def record_worker_heartbeat(
        self,
        *,
        healthy: bool,
        timestamp_seconds: float,
    ) -> None:
        """Perform the record worker heartbeat operation."""
        with self._lock:
            self._worker_heartbeat = {
                "status": "healthy" if healthy else "unavailable",
                "last_seen_unix": round(timestamp_seconds, 3),
            }

    def record_worker_batch(self, outcome: str) -> None:
        """Perform the record worker batch operation."""
        if outcome not in {"completed", "failed"}:
            raise ValueError("Worker batch outcome is invalid.")
        with self._lock:
            self._worker_batches[outcome] += 1

    def snapshot(self) -> dict[str, Any]:
        """Perform the snapshot operation."""
        with self._lock:
            requests: dict[str, dict[str, int]] = {}
            for (method, status_code), count in sorted(self._request_counts.items()):
                requests.setdefault(method, {})[str(status_code)] = count

            latency = {
                method: {
                    "count": int(values[0]),
                    "total_seconds": round(values[1], 6),
                    "max_seconds": round(values[2], 6),
                }
                for method, values in sorted(self._request_latency.items())
            }

            return {
                "uptime_seconds": round(
                    time.monotonic() - self._started_at,
                    3,
                ),
                "http_requests": requests,
                "http_latency": latency,
                "dependency_checks": {
                    name: "healthy" if healthy else "unavailable"
                    for name, healthy in sorted(self._dependency_checks.items())
                },
                "ml_predictions": dict(sorted(self._ml_predictions.items())),
                "worker": {
                    "heartbeat": dict(self._worker_heartbeat),
                    "batches": dict(sorted(self._worker_batches.items())),
                },
            }


process_metrics = ProcessMetrics()


class RequestObservabilityMiddleware:
    """Attach an opaque request ID and record aggregate request metrics."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        context_token = request_id_context.set(request_id)
        started_at = time.monotonic()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            """Perform the send with request id operation."""
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            process_metrics.record_request(
                scope.get("method", "UNKNOWN"),
                status_code,
                time.monotonic() - started_at,
            )
            request_id_context.reset(context_token)
