"""Versioned API router for RouteRanker v1."""

from __future__ import annotations

from fastapi import APIRouter

from .analytics import router as analytics_router
from .data_coverage import router as data_coverage_router
from .eda import router as eda_router
from .forecast import router as forecast_router
from .forecast_analytics import router as forecast_analytics_router
from .health import router as health_router
from .live_analytics import router as live_analytics_router
from .optimization import router as optimization_router
from .replay import router as replay_router
from .ridership import router as ridership_router
from .system import router as system_router
from .tracker import router as tracker_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health_router)
api_v1_router.include_router(forecast_router)
api_v1_router.include_router(forecast_analytics_router)
api_v1_router.include_router(ridership_router)
api_v1_router.include_router(tracker_router)
api_v1_router.include_router(analytics_router)
api_v1_router.include_router(live_analytics_router)
api_v1_router.include_router(eda_router)
api_v1_router.include_router(data_coverage_router)
api_v1_router.include_router(system_router)
api_v1_router.include_router(replay_router)
api_v1_router.include_router(optimization_router)

router = api_v1_router
