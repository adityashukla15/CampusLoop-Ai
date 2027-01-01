"""Provide health application functionality."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.core.config import settings
from app.core.observability import process_metrics
from app.database.session import check_database_connection

router = APIRouter(tags=["Health"])
logger = logging.getLogger(__name__)


@router.get("/health")
async def health_check() -> dict[str, str]:
    """Perform the health check operation."""
    return {
        "status": "healthy",
        "application": settings.APP_NAME,
    }


@router.get("/ready")
async def readiness_check() -> dict[str, str]:
    """Perform the readiness check operation."""
    if settings.APP_ENV == "production" or settings.POSTGRES_READY_CHECK_ENABLED:
        try:
            await check_database_connection(settings)
        except Exception as exc:
            process_metrics.record_dependency_check("postgres", False)
            logger.error(
                "Readiness PostgreSQL request failed exception=%s",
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
        process_metrics.record_dependency_check("postgres", True)

    return {"status": "ready"}


@router.get("/metrics")
def metrics_check() -> dict:
    """Return process-local aggregate metrics without identity or path labels."""

    return process_metrics.snapshot()
