"""Provide test rate limit functionality and tests."""

from concurrent.futures import ThreadPoolExecutor

from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from app.core import rate_limit
from app.core.security import get_current_user
from app.main import app as campusloop_app
from app.core.rate_limit import (
    InMemoryRateLimiter,
    RateLimitPolicy,
    rate_limit_dependency,
)


def build_test_app(policy, identity_dependency=None):
    """Build test app."""
    app = FastAPI()
    limit_dependency = rate_limit_dependency(
        policy,
        identity_dependency,
    )

    @app.get(
        "/limited",
        dependencies=[Depends(limit_dependency)],
    )
    def limited():
        """Perform the limited operation."""
        return {"ok": True}

    @app.get("/health")
    def health():
        """Perform the health operation."""
        return {"status": "ok"}

    return app


def test_requests_under_limit_succeed_and_expose_limit_headers(monkeypatch):
    """Verify requests under limit succeed and expose limit headers."""
    monkeypatch.setattr(rate_limit, "rate_limiter", InMemoryRateLimiter())
    monkeypatch.setattr(rate_limit.settings, "RATE_LIMIT_ENABLED", True)
    policy = RateLimitPolicy("under-limit", 2, 60)
    client = TestClient(build_test_app(policy))

    first = client.get("/limited")
    second = client.get("/limited")

    assert first.status_code == 200
    assert first.headers["x-ratelimit-limit"] == "2"
    assert first.headers["x-ratelimit-remaining"] == "1"
    assert "x-ratelimit-reset" in first.headers
    assert second.status_code == 200
    assert second.headers["x-ratelimit-remaining"] == "0"


def test_exceeding_limit_returns_429_and_retry_after(monkeypatch):
    """Verify exceeding limit returns 429 and retry after."""
    monkeypatch.setattr(rate_limit, "rate_limiter", InMemoryRateLimiter())
    monkeypatch.setattr(rate_limit.settings, "RATE_LIMIT_ENABLED", True)
    client = TestClient(build_test_app(RateLimitPolicy("http-limit", 1, 60)))

    assert client.get("/limited").status_code == 200
    response = client.get("/limited")

    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "RATE_LIMIT_EXCEEDED"
    assert response.headers["retry-after"] == "60"
    assert response.headers["x-ratelimit-limit"] == "1"
    assert response.headers["x-ratelimit-remaining"] == "0"
    assert "x-ratelimit-reset" in response.headers


def test_sliding_window_expires_without_waiting():
    """Verify sliding window expires without waiting."""
    now = [100.0]
    limiter = InMemoryRateLimiter(clock=lambda: now[0])
    policy = RateLimitPolicy("window", 1, 10)

    assert limiter.check(policy, "user-a").allowed
    assert not limiter.check(policy, "user-a").allowed
    now[0] = 110.0
    assert limiter.check(policy, "user-a").allowed


def test_authenticated_users_have_separate_counters(monkeypatch):
    """Verify authenticated users have separate counters."""
    monkeypatch.setattr(rate_limit, "rate_limiter", InMemoryRateLimiter())
    monkeypatch.setattr(rate_limit.settings, "RATE_LIMIT_ENABLED", True)

    def authenticated_identity(request: Request):
        """Perform the authenticated identity operation."""
        return {"firebase_user": {"uid": request.headers["x-test-user"]}}

    client = TestClient(
        build_test_app(
            RateLimitPolicy("per-user", 1, 60),
            authenticated_identity,
        )
    )

    assert (
        client.get(
            "/limited",
            headers={"X-Test-User": "user-a"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/limited",
            headers={"X-Test-User": "user-a"},
        ).status_code
        == 429
    )
    assert (
        client.get(
            "/limited",
            headers={"X-Test-User": "user-b"},
        ).status_code
        == 200
    )


def test_unauthenticated_requests_use_socket_ip_not_forwarded_headers(
    monkeypatch,
):
    """Verify unauthenticated requests use socket ip not forwarded headers."""
    monkeypatch.setattr(rate_limit, "rate_limiter", InMemoryRateLimiter())
    monkeypatch.setattr(rate_limit.settings, "RATE_LIMIT_ENABLED", True)
    client = TestClient(
        build_test_app(RateLimitPolicy("per-ip", 1, 60)),
        client=("192.0.2.10", 1234),
    )

    assert (
        client.get(
            "/limited",
            headers={"X-Forwarded-For": "198.51.100.1"},
        ).status_code
        == 200
    )
    response = client.get(
        "/limited",
        headers={"X-Forwarded-For": "203.0.113.5"},
    )

    assert response.status_code == 429


def test_different_policies_have_independent_counters():
    """Verify different policies have independent counters."""
    limiter = InMemoryRateLimiter()
    strict = RateLimitPolicy("strict", 1, 60)
    relaxed = RateLimitPolicy("relaxed", 2, 60)

    assert limiter.check(strict, "user-a").allowed
    assert not limiter.check(strict, "user-a").allowed
    assert limiter.check(relaxed, "user-a").allowed


def test_concurrent_requests_cannot_exceed_limit():
    """Verify concurrent requests cannot exceed limit."""
    limiter = InMemoryRateLimiter()
    policy = RateLimitPolicy("concurrent", 7, 60)

    with ThreadPoolExecutor(max_workers=24) as executor:
        decisions = list(
            executor.map(
                lambda _: limiter.check(policy, "one-user"),
                range(80),
            )
        )

    assert sum(decision.allowed for decision in decisions) == 7


def test_expired_entries_are_cleaned_and_key_storage_is_bounded():
    """Verify expired entries are cleaned and key storage is bounded."""
    now = [0.0]
    limiter = InMemoryRateLimiter(
        max_entries=2,
        clock=lambda: now[0],
        cleanup_interval=1000,
    )
    policy = RateLimitPolicy("bounded", 5, 10)

    assert limiter.check(policy, "user-a").allowed
    assert limiter.check(policy, "user-b").allowed
    assert not limiter.check(policy, "user-c").allowed
    assert limiter.tracked_key_count == 2

    now[0] = 10.0
    limiter.cleanup()

    assert limiter.tracked_key_count == 0
    assert limiter.check(policy, "user-c").allowed


def test_health_endpoint_is_not_limited(monkeypatch):
    """Verify health endpoint is not limited."""
    monkeypatch.setattr(rate_limit, "rate_limiter", InMemoryRateLimiter())
    monkeypatch.setattr(rate_limit.settings, "RATE_LIMIT_ENABLED", True)
    client = TestClient(build_test_app(RateLimitPolicy("health-test", 1, 60)))

    assert client.get("/limited").status_code == 200
    assert client.get("/limited").status_code == 429
    assert client.get("/health").status_code == 200


def test_disabled_rate_limiting_preserves_endpoint_behavior(monkeypatch):
    """Verify disabled rate limiting preserves endpoint behavior."""
    limiter = InMemoryRateLimiter()
    monkeypatch.setattr(rate_limit, "rate_limiter", limiter)
    monkeypatch.setattr(rate_limit.settings, "RATE_LIMIT_ENABLED", False)
    client = TestClient(build_test_app(RateLimitPolicy("disabled", 1, 60)))

    assert client.get("/limited").status_code == 200
    assert client.get("/limited").status_code == 200
    assert limiter.tracked_key_count == 0


def test_actual_write_routes_are_limited_but_health_is_not():
    """Verify actual write routes are limited but health is not."""
    protected_routes = {
        ("/api/v1/queues/{queue_id}/entries", "POST"): "queue-write",
        ("/api/v1/queues/entries/{entry_id}/cancel", "PATCH"): "queue-write",
        ("/api/v1/events/{event_id}/register", "POST"): "queue-write",
        ("/api/v1/lost-found/reports", "POST"): "write",
        ("/api/v1/lost-found/reports/{report_id}/images", "POST"): "upload",
        ("/api/v1/auth/verify", "POST"): "auth",
    }
    checked_paths = set()

    def collect_routes(router, prefix=""):
        """Perform the collect routes operation."""
        for route in router.routes:
            included_router = getattr(route, "original_router", None)
            if included_router is not None:
                yield from collect_routes(
                    included_router,
                    prefix + route.include_context.prefix,
                )
            elif getattr(route, "path", None) is not None:
                yield prefix + route.path, route

    routes = list(collect_routes(campusloop_app))

    for path, route in routes:
        for method in getattr(route, "methods", set()):
            route_key = (path, method)
            expected_policy = protected_routes.get(route_key)
            if expected_policy is None:
                continue
            route_policies = {
                getattr(dependency.call, "rate_limit_policy", None).name
                for dependency in route.dependant.dependencies
                if getattr(dependency.call, "rate_limit_policy", None) is not None
            }
            assert expected_policy in route_policies
            checked_paths.add(route_key)

    assert checked_paths == set(protected_routes)

    for path, route in routes:
        if not path.startswith("/api/v1/"):
            continue
        if not (
            getattr(route, "methods", set())
            & {
                "POST",
                "PUT",
                "PATCH",
                "DELETE",
            }
        ):
            continue
        assert any(
            getattr(
                getattr(dependency.call, "rate_limit_policy", None),
                "name",
                None,
            )
            for dependency in route.dependant.dependencies
        ), f"Missing rate limit policy for {route.methods} {path}"

    health_route = next(route for path, route in routes if path == "/api/v1/health")
    health_policies = [
        getattr(dependency.call, "rate_limit_policy", None)
        for dependency in health_route.dependant.dependencies
    ]
    assert not any(health_policies)


def test_real_auth_verification_route_returns_rate_limit_response(
    monkeypatch,
):
    """Verify real auth verification route returns rate limit response."""
    monkeypatch.setattr(rate_limit, "rate_limiter", InMemoryRateLimiter())
    monkeypatch.setattr(rate_limit.settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setitem(
        campusloop_app.dependency_overrides,
        get_current_user,
        lambda: {"uid": "rate-limit-test-user"},
    )
    client = TestClient(campusloop_app)

    responses = [
        client.post("/api/v1/auth/verify")
        for _ in range(rate_limit.AUTH_POLICY.requests)
    ]
    limited = client.post("/api/v1/auth/verify")

    assert all(response.status_code == 200 for response in responses)
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == str(rate_limit.AUTH_POLICY.window_seconds)
