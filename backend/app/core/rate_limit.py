"""Provide rate limit application functionality."""

import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request, Response, status

from app.core.config import settings


@dataclass(frozen=True)
class RateLimitPolicy:
    """Represent RateLimitPolicy data and behavior."""

    name: str
    requests: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    """Represent RateLimitDecision data and behavior."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int
    reset_after_seconds: int


class InMemoryRateLimiter:
    """Thread-safe sliding-window limiter bounded by active identity keys."""

    def __init__(
        self,
        *,
        max_entries: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
        cleanup_interval: int = 64,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least one.")
        if cleanup_interval < 1:
            raise ValueError("cleanup_interval must be at least one.")

        self._max_entries = max_entries
        self._clock = clock
        self._cleanup_interval = cleanup_interval
        self._entries: dict[
            tuple[str, str],
            tuple[int, deque[float]],
        ] = {}
        self._lock = threading.Lock()
        self._checks = 0

    def _remove_expired(self, now: float) -> None:
        """Remove expired."""
        expired_keys = [
            key
            for key, (entry_window, timestamps) in self._entries.items()
            if not timestamps or timestamps[-1] <= now - entry_window
        ]
        for key in expired_keys:
            del self._entries[key]

    @property
    def tracked_key_count(self) -> int:
        """Return the number of currently tracked identity keys."""
        with self._lock:
            return len(self._entries)

    def check(
        self,
        policy: RateLimitPolicy,
        identity: str,
    ) -> RateLimitDecision:
        """Perform the check operation."""
        if policy.requests < 1 or policy.window_seconds < 1:
            raise ValueError("Rate-limit policies must be positive.")
        if not identity:
            raise ValueError("Rate-limit identity must be non-empty.")

        now = self._clock()
        key = (policy.name, identity)

        with self._lock:
            bucket = self._entries.get(key)
            timestamps = bucket[1] if bucket is not None else None
            if timestamps is not None:
                cutoff = now - policy.window_seconds
                while timestamps and timestamps[0] <= cutoff:
                    timestamps.popleft()
                if not timestamps:
                    del self._entries[key]
                    timestamps = None

            self._checks += 1
            if self._checks >= self._cleanup_interval:
                self._remove_expired(now)
                self._checks = 0
                bucket = self._entries.get(key)
                timestamps = bucket[1] if bucket is not None else None

            if timestamps is not None and len(timestamps) >= policy.requests:
                retry_after = max(
                    1,
                    math.ceil(timestamps[0] + policy.window_seconds - now),
                )
                return RateLimitDecision(
                    allowed=False,
                    limit=policy.requests,
                    remaining=0,
                    retry_after_seconds=retry_after,
                    reset_after_seconds=retry_after,
                )

            if timestamps is None:
                if len(self._entries) >= self._max_entries:
                    self._remove_expired(now)
                if len(self._entries) >= self._max_entries:
                    earliest_expiry = min(
                        timestamps[-1] + window_seconds
                        for window_seconds, timestamps in self._entries.values()
                        if timestamps
                    )
                    retry_after_seconds = max(
                        1,
                        math.ceil(earliest_expiry - now),
                    )
                    return RateLimitDecision(
                        allowed=False,
                        limit=policy.requests,
                        remaining=0,
                        retry_after_seconds=retry_after_seconds,
                        reset_after_seconds=retry_after_seconds,
                    )
                timestamps = deque()
                self._entries[key] = (policy.window_seconds, timestamps)

            timestamps.append(now)
            reset_after = max(
                1,
                math.ceil(timestamps[0] + policy.window_seconds - now),
            )
            return RateLimitDecision(
                allowed=True,
                limit=policy.requests,
                remaining=policy.requests - len(timestamps),
                retry_after_seconds=0,
                reset_after_seconds=reset_after,
            )

    def clear(self) -> None:
        """Perform the clear operation."""
        with self._lock:
            self._entries.clear()
            self._checks = 0

    def cleanup(self) -> None:
        """Perform the cleanup operation."""
        now = self._clock()
        with self._lock:
            self._remove_expired(now)


rate_limiter = InMemoryRateLimiter(
    max_entries=settings.RATE_LIMIT_MAX_TRACKED_KEYS,
)

AUTH_POLICY = RateLimitPolicy(
    "auth",
    settings.RATE_LIMIT_AUTH_REQUESTS,
    settings.RATE_LIMIT_AUTH_WINDOW_SECONDS,
)
QUEUE_WRITE_POLICY = RateLimitPolicy(
    "queue-write",
    settings.RATE_LIMIT_QUEUE_WRITE_REQUESTS,
    settings.RATE_LIMIT_QUEUE_WRITE_WINDOW_SECONDS,
)
UPLOAD_POLICY = RateLimitPolicy(
    "upload",
    settings.RATE_LIMIT_UPLOAD_REQUESTS,
    settings.RATE_LIMIT_UPLOAD_WINDOW_SECONDS,
)
WRITE_POLICY = RateLimitPolicy(
    "write",
    settings.RATE_LIMIT_WRITE_REQUESTS,
    settings.RATE_LIMIT_WRITE_WINDOW_SECONDS,
)


def _identity_from_user(user: Any) -> str:
    """Perform the identity from user operation."""
    if isinstance(user, dict):
        firebase_user = user.get("firebase_user")
        if isinstance(firebase_user, dict) and firebase_user.get("uid"):
            return str(firebase_user["uid"])
        if user.get("uid"):
            return str(user["uid"])
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={
            "code": "RATE_LIMIT_IDENTITY_UNAVAILABLE",
            "message": "Authenticated identity is unavailable.",
        },
    )


def _client_ip(request: Request) -> str:
    # Forwarded headers are deliberately ignored unless a trusted proxy layer
    # is explicitly configured outside this application.
    """Perform the client ip operation."""
    if request.client is None or not request.client.host:
        return "unknown"
    return request.client.host


def _enforce_limit(
    policy: RateLimitPolicy,
    identity: str,
) -> RateLimitDecision:
    """Perform the enforce limit operation."""
    decision = rate_limiter.check(policy, identity)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "RATE_LIMIT_EXCEEDED",
                "message": "Too many requests. Please retry later.",
            },
            headers={
                "Retry-After": str(decision.retry_after_seconds),
                "X-RateLimit-Limit": str(decision.limit),
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(
                    int(time.time()) + decision.reset_after_seconds
                ),
            },
        )
    return decision


def rate_limit_dependency(
    policy: RateLimitPolicy,
    identity_dependency: Callable[..., Any] | None = None,
):
    """Create a FastAPI dependency keyed by verified UID or socket IP."""

    if identity_dependency is None:

        async def enforce_by_ip(
            request: Request,
            response: Response,
        ) -> None:
            """Perform the enforce by ip operation."""
            if settings.RATE_LIMIT_ENABLED:
                decision = _enforce_limit(policy, _client_ip(request))
                _set_rate_limit_headers(response, decision)

        enforce_by_ip.rate_limit_policy = policy
        return enforce_by_ip

    async def enforce_by_user(
        response: Response,
        user: Any = Depends(identity_dependency),
    ) -> None:
        """Perform the enforce by user operation."""
        if settings.RATE_LIMIT_ENABLED:
            decision = _enforce_limit(policy, _identity_from_user(user))
            _set_rate_limit_headers(response, decision)

    enforce_by_user.rate_limit_policy = policy
    return enforce_by_user


def _set_rate_limit_headers(
    response: Response,
    decision: RateLimitDecision,
) -> None:
    """Perform the set rate limit headers operation."""
    response.headers["X-RateLimit-Limit"] = str(decision.limit)
    response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
    response.headers["X-RateLimit-Reset"] = str(
        int(time.time()) + decision.reset_after_seconds
    )
