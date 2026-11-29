"""Versioned EDA endpoints derived only from observed CTA daily ridership."""

from __future__ import annotations

import logging
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from ...core.config import Settings, get_settings
from ...schemas.analytics import SeriesGranularityLiteral
from ...schemas.eda import (
    EdaAnomaliesResponse,
    EdaCorrelationsResponse,
    EdaSummaryResponse,
    EdaTrendsResponse,
)
from ...services.analytics_common import (
    AnalyticsConfigurationError,
    AnalyticsDataError,
    AnalyticsDataset,
    AnalyticsValidationError,
)
from ...services.analytics_service import AnalyticsService
from ...services.eda_service import EdaService

from .analytics import get_analytics_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["eda"])

DatasetQuery = Annotated[
    AnalyticsDataset,
    Query(description="Historical dataset scope; frozen_raw by default."),
]
StartDateQuery = Annotated[date | None, Query(description="Inclusive ISO start date.")]
EndDateQuery = Annotated[date | None, Query(description="Inclusive ISO end date.")]
RoutesQuery = Annotated[
    list[str] | None,
    Query(description="Optional repeated route identifiers; omitted means all observed routes."),
]
RouteLimitQuery = Annotated[int, Query(ge=1, le=50)]
GranularityQuery = Annotated[
    SeriesGranularityLiteral,
    Query(description="Calendar bucket: day, week, or month."),
]


@lru_cache(maxsize=4)
def build_eda_service(settings: Settings, analytics: AnalyticsService) -> EdaService:
    """Return one process-cached EDA service per dependency pair."""
    return EdaService(settings, analytics)


def get_eda_service(
    settings: Settings = Depends(get_settings),
    analytics: AnalyticsService = Depends(get_analytics_service),
) -> EdaService:
    """Return the cached EDA service."""
    return build_eda_service(settings, analytics)


def _call(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Map analytics-layer errors to the existing structured error envelope."""
    try:
        return operation(*args, **kwargs)
    except AnalyticsValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc)},
        ) from exc
    except AnalyticsConfigurationError as exc:
        logger.warning("EDA configuration is invalid")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_configuration_error",
                "message": "Historical analytics configuration is invalid",
            },
        ) from exc
    except AnalyticsDataError as exc:
        logger.warning("Historical ridership data is unavailable for EDA")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_data_unavailable",
                "message": "Historical ridership data is unavailable",
            },
        ) from exc


@router.get(
    "/eda/summary",
    response_model=EdaSummaryResponse,
    summary="Exploratory summary of observed CTA ridership",
)
def eda_summary(
    service: EdaService = Depends(get_eda_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    route_limit: RouteLimitQuery = 20,
) -> EdaSummaryResponse:
    """Return descriptive statistics, distributions, patterns, and findings."""
    return _call(
        service.summary,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        route_limit=route_limit,
    )


@router.get(
    "/eda/trends",
    response_model=EdaTrendsResponse,
    summary="Calendar trends and day-of-week seasonality",
)
def eda_trends(
    service: EdaService = Depends(get_eda_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    granularity: GranularityQuery = "month",
) -> EdaTrendsResponse:
    """Return observed calendar trends with daily-level seasonality only."""
    return _call(
        service.trends,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        granularity=granularity,
    )


@router.get(
    "/eda/anomalies",
    response_model=EdaAnomaliesResponse,
    summary="IQR anomaly candidates in observed daily ridership",
)
def eda_anomalies(
    service: EdaService = Depends(get_eda_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    route_limit: RouteLimitQuery = 20,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EdaAnomaliesResponse:
    """Return observed values outside a documented route-specific IQR fence."""
    return _call(
        service.anomalies,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        route_limit=route_limit,
        limit=limit,
    )


@router.get(
    "/eda/correlations",
    response_model=EdaCorrelationsResponse,
    summary="Aligned route-pair correlations from observed daily ridership",
)
def eda_correlations(
    service: EdaService = Depends(get_eda_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    route_limit: Annotated[int, Query(ge=2, le=20)] = 8,
    min_observations: Annotated[int, Query(ge=2, le=730)] = 30,
) -> EdaCorrelationsResponse:
    """Return Pearson correlations only where aligned observations are sufficient."""
    return _call(
        service.correlations,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        route_limit=route_limit,
        min_observations=min_observations,
    )
