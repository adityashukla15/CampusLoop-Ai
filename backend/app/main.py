"""Provide main application functionality."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import api_router
from app.core.config import settings
from app.core.cors import configure_cors
from app.core.exception_handlers import configure_exception_handlers
from app.core.logging_config import configure_logging
from app.core.observability import RequestObservabilityMiddleware
from app.core.security_middleware import (
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.database.session import dispose_database


if settings.APP_COMPONENT != "api":
    raise RuntimeError("The notification-worker component cannot start the HTTP API.")


configure_logging(
    app_env=settings.APP_ENV,
    log_level=settings.LOG_LEVEL,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Perform the lifespan operation."""
    yield
    await dispose_database()


app = FastAPI(
    title=settings.APP_NAME,
    description="CampusLoop AI - Smarter Campus. Less Waiting. Nothing Lost.",
    version="1.0.0",
    debug=False,
    lifespan=lifespan,
)

configure_exception_handlers(app)

app.include_router(
    api_router,
    prefix=settings.API_V1_PREFIX,
)


@app.get("/", tags=["Root"])
async def root():
    """Perform the root operation."""
    return {
        "message": "Welcome to CampusLoop AI API",
        "docs": "/docs",
        "health": f"{settings.API_V1_PREFIX}/health",
    }


app.add_middleware(RequestObservabilityMiddleware)
app.add_middleware(RequestSizeLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
configure_cors(app)
