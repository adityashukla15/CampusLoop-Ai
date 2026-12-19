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


configure_logging(
    app_env=settings.APP_ENV,
    log_level=settings.LOG_LEVEL,
)


app = FastAPI(
    title=settings.APP_NAME,
    description="CampusLoop AI - Smarter Campus. Less Waiting. Nothing Lost.",
    version="1.0.0",
    debug=False,
)

configure_exception_handlers(app)

app.include_router(
    api_router,
    prefix=settings.API_V1_PREFIX,
)


@app.get("/", tags=["Root"])
async def root():
    return {
        "message": "Welcome to CampusLoop AI API",
        "docs": "/docs",
        "health": f"{settings.API_V1_PREFIX}/health",
    }


configure_cors(app)
app.add_middleware(RequestObservabilityMiddleware)
app.add_middleware(RequestSizeLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
