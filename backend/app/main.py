from fastapi import FastAPI

from app.api.router import api_router
from app.core.config import settings
from app.core.cors import configure_cors


app = FastAPI(
    title=settings.APP_NAME,
    description="CampusLoop AI - Smarter Campus. Less Waiting. Nothing Lost.",
    version="1.0.0",
    debug=settings.DEBUG,
)

configure_cors(app)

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
