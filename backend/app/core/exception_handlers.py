import logging
import traceback

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


logger = logging.getLogger(__name__)


async def handle_request_validation_error(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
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
    _request: Request,
    exc: Exception,
) -> JSONResponse:
    frames = traceback.extract_tb(exc.__traceback__)[-5:]
    location = " <- ".join(
        f"{frame.name}:{frame.lineno}" for frame in frames
    ) or "unknown"
    logger.error(
        "Unhandled API exception type=%s location=%s",
        type(exc).__name__,
        location,
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred.",
            }
        },
    )


def configure_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(
        RequestValidationError,
        handle_request_validation_error,
    )
    app.add_exception_handler(Exception, handle_unexpected_exception)
