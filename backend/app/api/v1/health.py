import logging

from fastapi import APIRouter, HTTPException, status

from app.core.config import settings
from app.core.observability import process_metrics
from app.database.firestore import get_firestore_client

router = APIRouter(tags=["Health"])
logger = logging.getLogger(__name__)


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {
        "status": "healthy",
        "application": settings.APP_NAME,
    }


@router.get("/ready")
def readiness_check() -> dict[str, str]:
    try:
        get_firestore_client().collection("campuses").limit(1).get(
            timeout=2
        )
    except Exception as exc:
        process_metrics.record_dependency_check("firestore", False)
        logger.error(
            "Readiness check failed (%s).",
            type(exc).__name__,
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
