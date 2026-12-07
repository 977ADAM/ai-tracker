"""Aggregates the resource routers; the `/api/v1` prefix is added in main.py."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routers import (
    analytics,
    budgets,
    config,
    database_browser,
    health,
    pricing,
    projects,
    prompt_executions,
    provider_settings,
    schedules,
    search_settings,
    seo_settings,
    usage,
    version,
)

api_router = APIRouter()
api_router.include_router(config.router)
api_router.include_router(provider_settings.router)
api_router.include_router(search_settings.router)
api_router.include_router(seo_settings.router)
api_router.include_router(pricing.router)
api_router.include_router(usage.router)
api_router.include_router(database_browser.router)
api_router.include_router(projects.router)
api_router.include_router(prompt_executions.router)
api_router.include_router(budgets.router)
api_router.include_router(schedules.router)
api_router.include_router(analytics.router)
api_router.include_router(health.router)
api_router.include_router(version.router)
