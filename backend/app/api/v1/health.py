import logging

from fastapi import APIRouter, HTTPException, status

from app.core.config import settings
from app.core.observability import process_metrics
from app.database.firestore import get_firestore_client

router = APIRouter(tags=["Health"])
logger = logging.getLogger(__name__)


def _sanitized_dependency_category(exc: Exception) -> str:
    exception_name = type(exc).__name__

    if isinstance(exc, RuntimeError):
        message = str(exc).lower()
        if "project" in message:
            return "firebase_project_mismatch"
        if "credentials file" in message or "unreadable" in message:
            return "firebase_credentials_unavailable"
        if "adc" in message:
            return "firebase_adc_unavailable"
        return "firebase_initialization_error"

    if exception_name in {
        "PermissionDenied",
        "Unauthenticated",
        "Forbidden",
    }:
        return "firestore_permission_denied"
    if exception_name in {"DeadlineExceeded", "RetryError"}:
        return "firestore_timeout"
    if exception_name in {"Unavailable", "ServiceUnavailable"}:
        return "firestore_unavailable"
    if exception_name in {"NotFound", "FailedPrecondition"}:
        return "firestore_resource_unavailable"
    if "credential" in exception_name.lower() or "auth" in exception_name.lower():
        return "firebase_authentication_error"
    return "firestore_request_error"



@router.get("/health")
async def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "application": settings.APP_NAME,
    }


@router.get("/ready")
def readiness_check() -> dict[str, str]:
    try:
        firestore_client = get_firestore_client()
    except Exception as exc:
        process_metrics.record_dependency_check("firestore", False)
        logger.error(
            "Readiness Firebase initialization failed exception=%s category=%s",
            type(exc).__name__,
            _sanitized_dependency_category(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "unavailable",
                "code": "DEPENDENCY_UNAVAILABLE",
                "message": "A required service is temporarily unavailable.",
            },
        ) from exc

    try:
        firestore_client.collection("campuses").limit(1).get(timeout=2)
    except Exception as exc:
        process_metrics.record_dependency_check("firestore", False)
        logger.error(
            "Readiness Firestore request failed exception=%s category=%s",
            type(exc).__name__,
            _sanitized_dependency_category(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "unavailable",
                "code": "DEPENDENCY_UNAVAILABLE",
                "message": "A required service is temporarily unavailable.",
            },
        ) from exc

    process_metrics.record_dependency_check("firestore", True)
    return {"status": "ready"}


@router.get("/metrics")
def metrics_check() -> dict:
    """Return process-local aggregate metrics without identity or path labels."""

    return process_metrics.snapshot()
