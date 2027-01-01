"""Provide exception handlers application functionality."""

import logging
import traceback

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.config import settings


logger = logging.getLogger(__name__)


async def handle_request_validation_error(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """Handle request validation error."""
    errors = [
        {
            "type": error.get("type", "value_error"),
            "loc": error.get("loc", ()),
            "msg": "Invalid request value.",
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"detail": errors},
    )


async def handle_unexpected_exception(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """Handle unexpected exception."""
    frames = traceback.extract_tb(exc.__traceback__)[-5:]
    location = (
        " <- ".join(f"{frame.name}:{frame.lineno}" for frame in frames) or "unknown"
    )
    logger.error(
        "Unhandled API exception type=%s location=%s",
        type(exc).__name__,
        location,
        extra={"request_id": getattr(request.state, "request_id", None)},
    )
    headers = {}
    request_id = getattr(request.state, "request_id", None)
    if request_id:
        headers["X-Request-ID"] = request_id
    origin = request.headers.get("origin")
    allowed_origins = [*settings.CORS_ORIGINS, *settings.CORS_PREVIEW_ORIGINS]
    if origin and origin in allowed_origins:
        headers.update(
            {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Vary": "Origin",
            }
        )
        if request_id:
            headers["X-Request-ID"] = request_id

    return JSONResponse(
        status_code=500,
        headers=headers,
        content={
            "detail": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred.",
            }
        },
    )


def configure_exception_handlers(app: FastAPI) -> None:
    """Perform the configure exception handlers operation."""
    app.add_exception_handler(
        RequestValidationError,
        handle_request_validation_error,
    )
    app.add_exception_handler(Exception, handle_unexpected_exception)
