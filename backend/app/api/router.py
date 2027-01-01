"""Provide router application functionality."""

from fastapi import APIRouter

from app.api.v1.health import router as health_router
from app.api.v1.auth_v2 import router as auth_v2_router
from app.api.v1.campuses_v2 import router as campuses_v2_router
from app.api.v1.postgres_features import router as postgres_features_router
from app.core.config import settings


api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_v2_router)
api_router.include_router(campuses_v2_router)
api_router.include_router(postgres_features_router)

if settings.FIREBASE_COMPATIBILITY_ROUTES_ENABLED:
    from app.api.v1.announcements import router as announcements_router
    from app.api.v1.auth import admin_router, router as auth_router
    from app.api.v1.campuses import router as campuses_router
    from app.api.v1.events import router as events_router
    from app.api.v1.lost_found import router as lost_found_router
    from app.api.v1.notifications import router as notifications_router
    from app.api.v1.queues import router as queues_router

    api_router.include_router(auth_router)
    api_router.include_router(admin_router)
    api_router.include_router(campuses_router)
    api_router.include_router(queues_router)
    api_router.include_router(notifications_router)
    api_router.include_router(lost_found_router)
    api_router.include_router(announcements_router)
    api_router.include_router(events_router)
