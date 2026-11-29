"""Versioned endpoints for evidence-backed CTA route optimization.

These endpoints describe hypothetical scenarios from real historical ridership
and verified GTFS-derived schedules. They never present a simulation as an
actual CTA operational change or use live vehicle telemetry as evidence.
"""

from __future__ import annotations

import logging
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from ...core.config import Settings, get_settings
from ...schemas.optimization import (
    OptimizationDemandBandsResponse,
    OptimizationOpportunitiesResponse,
    OptimizationSummaryResponse,
    ScenarioRequest,
    ScenarioResponse,
)
from ...services.analytics_common import (
    AnalyticsConfigurationError,
    AnalyticsDataError,
    AnalyticsDataset,
    AnalyticsMetric,
    AnalyticsValidationError,
)
from ...services.analytics_service import MAX_LIMIT, AnalyticsService
from ...services.optimization_service import OptimizationService

from .analytics import get_analytics_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["optimization"])

DatasetQuery = Annotated[
    AnalyticsDataset,
    Query(description="Historical ridership dataset scope; defaults to frozen raw."),
]
StartDateQuery = Annotated[date | None, Query(description="Inclusive ISO start date.")]
EndDateQuery = Annotated[date | None, Query(description="Inclusive ISO end date.")]
MetricQuery = Annotated[
    AnalyticsMetric,
    Query(description="Observed ridership metric used for performance scoring."),
]
LimitQuery = Annotated[int, Query(ge=1, le=MAX_LIMIT)]


@lru_cache(maxsize=4)
def build_optimization_service(
    settings: Settings, analytics: AnalyticsService
) -> OptimizationService:
    """Return one process-cached optimization service per dependency pair."""
    return OptimizationService(settings, analytics)


def get_optimization_service(
    settings: Settings = Depends(get_settings),
    analytics: AnalyticsService = Depends(get_analytics_service),
) -> OptimizationService:
    """Return the cached optimization service."""
    try:
        return build_optimization_service(settings, analytics)
    except AnalyticsValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc)},
        ) from exc
    except AnalyticsConfigurationError as exc:
        logger.warning("Optimization configuration is invalid")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_configuration_error",
                "message": "Optimization configuration is invalid",
            },
        ) from exc


def _call(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Map optimization-layer errors to the existing structured envelope."""
    try:
        return operation(*args, **kwargs)
    except AnalyticsValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc)},
        ) from exc
    except AnalyticsConfigurationError as exc:
        logger.warning("Optimization configuration is invalid")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_configuration_error",
                "message": "Optimization configuration is invalid",
            },
        ) from exc
    except AnalyticsDataError as exc:
        logger.warning("Verified optimization evidence is unavailable")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_data_unavailable",
                "message": "Verified optimization evidence is unavailable",
            },
        ) from exc


@router.get(
    "/optimization/demand-bands",
    response_model=OptimizationDemandBandsResponse,
    summary="Classify routes by observed demand",
)
def demand_bands(
    service: OptimizationService = Depends(get_optimization_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    metric: MetricQuery = AnalyticsMetric.AVG_DAILY_RIDES,
) -> OptimizationDemandBandsResponse:
    """Return high-, low-, and typical-demand routes from real ridership only."""
    return _call(
        service.demand_bands,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        metric=metric,
    )


@router.get(
    "/optimization/routes/{route}/summary",
    response_model=OptimizationSummaryResponse,
    summary="Route-level optimization evidence summary",
)
def route_summary(
    route: str,
    service: OptimizationService = Depends(get_optimization_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    metric: MetricQuery = AnalyticsMetric.AVG_DAILY_RIDES,
) -> OptimizationSummaryResponse:
    """Return demand, schedule, comparison, gap signal, and provenance for one route."""
    return _call(
        service.route_summary,
        route,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        metric=metric,
    )


@router.get(
    "/optimization/opportunities",
    response_model=OptimizationOpportunitiesResponse,
    summary="Rank evidence-backed optimization opportunities",
)
def opportunities(
    service: OptimizationService = Depends(get_optimization_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    metric: MetricQuery = AnalyticsMetric.AVG_DAILY_RIDES,
    limit: LimitQuery = 20,
) -> OptimizationOpportunitiesResponse:
    """Rank routes with aligned real ridership and verified schedule evidence."""
    return _call(
        service.opportunities,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        metric=metric,
        limit=limit,
    )


@router.post(
    "/optimization/scenarios",
    response_model=ScenarioResponse,
    summary="Simulate a hypothetical schedule change",
)
def scenario(
    payload: ScenarioRequest,
    service: OptimizationService = Depends(get_optimization_service),
) -> ScenarioResponse:
    """Compare real baseline service with a hypothetical service adjustment."""
    return _call(service.scenario, payload)
