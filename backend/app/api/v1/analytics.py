"""Read-only historical CTA ridership analytics endpoints.

All values returned here come from actual frozen or explicitly provisional
historical ridership observations. Live vehicle telemetry is never used.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Annotated, Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from ...core.config import Settings, get_settings
from ...schemas.analytics import (
    DataQualityResponse,
    DayOfWeekResponse,
    NetworkContributionResponse,
    NetworkSummaryResponse,
    PeakPeriodsResponse,
    RouteComparisonResponse,
    RouteExtremesResponse,
    RouteRankingResponse,
    RoutesResponse,
    TemporalSeriesResponse,
)
from ...services.analytics_common import (
    AnalyticsConfigurationError,
    AnalyticsDataError,
    AnalyticsDataset,
    AnalyticsMetric,
    AnalyticsValidationError,
    DirectionLiteral,
    ExpectedRoutesLiteral,
    SeriesGranularityLiteral,
)
from ...services.analytics_service import AnalyticsService, build_analytics_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["analytics"])

DatasetQuery = Annotated[
    AnalyticsDataset,
    Query(description="Historical dataset scope; defaults to the frozen raw window."),
]
StartDateQuery = Annotated[date | None, Query(description="Inclusive ISO start date.")]
EndDateQuery = Annotated[date | None, Query(description="Inclusive ISO end date.")]
RoutesQuery = Annotated[
    list[str] | None,
    Query(description="Repeated route identifiers; strings such as X9 are preserved."),
]
MetricQuery = Annotated[
    AnalyticsMetric,
    Query(description="Descriptive metric used for values and rankings."),
]
LimitQuery = Annotated[int, Query(ge=1, le=200)]
TopQuery = Annotated[int | None, Query(ge=1, le=200, description="Audit-compatible alias for limit.")]
MinObservationsQuery = Annotated[
    int | None,
    Query(ge=1, le=730, description="Minimum observed days required for a ranked route."),
]
SeriesGranularityQuery = Annotated[
    SeriesGranularityLiteral,
    Query(description="Calendar bucket: day, week, or month."),
]
PeakGranularityQuery = Annotated[
    str,
    Query(
        description=(
            "Supported peak bucket: day_of_week, week, month, or weekday_weekend. "
            "Hourly ridership is not available."
        )
    ),
]


def get_analytics_service(settings: Settings = Depends(get_settings)) -> AnalyticsService:
    """Return the process-cached analytics service."""
    try:
        return build_analytics_service(settings)
    except AnalyticsConfigurationError as exc:
        logger.exception("Historical analytics configuration is invalid")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_configuration_error",
                "message": "Historical analytics configuration is invalid",
            },
        ) from exc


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
        logger.exception("Historical analytics configuration is invalid")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_configuration_error",
                "message": "Historical analytics configuration is invalid",
            },
        ) from exc
    except AnalyticsDataError as exc:
        logger.warning("Historical ridership data is unavailable")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_data_unavailable",
                "message": "Historical ridership data is unavailable",
            },
        ) from exc


@router.get(
    "/analytics/routes",
    response_model=RoutesResponse,
    summary="Observed ridership by route",
)
def route_summaries(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    min_observation_days: MinObservationsQuery = None,
) -> RoutesResponse:
    """Return actual total and average daily ridership for observed routes."""
    return _call(
        service.routes,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        min_observation_days=min_observation_days,
    )


@router.get(
    "/analytics/routes/ranking",
    response_model=RouteRankingResponse,
    summary="Deterministic route performance ranking",
)
def route_ranking(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    metric: MetricQuery = AnalyticsMetric.AVG_DAILY_RIDES,
    direction: DirectionLiteral = "desc",
    limit: LimitQuery = 20,
    min_observation_days: MinObservationsQuery = None,
) -> RouteRankingResponse:
    """Rank routes using a documented descriptive metric and stable tie-break."""
    return _call(
        service.route_ranking,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        metric=metric,
        direction=direction,
        limit=limit,
        min_observation_days=min_observation_days,
    )


@router.get(
    "/analytics/routes/extremes",
    response_model=RouteExtremesResponse,
    summary="Highest and lowest performing routes",
)
def route_extremes(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    metric: MetricQuery = AnalyticsMetric.AVG_DAILY_RIDES,
    limit: LimitQuery = 20,
    min_observation_days: MinObservationsQuery = None,
) -> RouteExtremesResponse:
    """Return highest and lowest routes from the same deterministic ranking."""
    return _call(
        service.route_extremes,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        metric=metric,
        limit=limit,
        min_observation_days=min_observation_days,
    )


@router.get(
    "/analytics/temporal/series",
    response_model=TemporalSeriesResponse,
    summary="Daily, weekly, or monthly ridership series",
)
def temporal_series(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    granularity: SeriesGranularityQuery = "day",
    metric: MetricQuery = AnalyticsMetric.TOTAL_RIDES,
) -> TemporalSeriesResponse:
    """Return real observed series by calendar bucket, optionally by route."""
    return _call(
        service.temporal_series,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        granularity=granularity,
        metric=metric,
    )


@router.get(
    "/analytics/temporal/day-of-week",
    response_model=DayOfWeekResponse,
    summary="Day-of-week ridership comparison",
)
def day_of_week(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    metric: MetricQuery = AnalyticsMetric.AVG_DAILY_RIDES,
) -> DayOfWeekResponse:
    """Compare observed ridership across Monday through Sunday buckets."""
    return _call(
        service.day_of_week,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        metric=metric,
    )


@router.get(
    "/analytics/temporal/peak-periods",
    response_model=PeakPeriodsResponse,
    summary="Highest supported demand periods",
)
def peak_periods(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    routes: RoutesQuery = None,
    granularity: PeakGranularityQuery = "day_of_week",
    top: TopQuery = None,
    limit: LimitQuery = 10,
) -> PeakPeriodsResponse:
    """Rank supported daily-level peak buckets; hourly peaks are not available."""
    return _call(
        service.peak_periods,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        routes=routes or (),
        granularity=granularity,
        limit=top if top is not None else limit,
    )


@router.get(
    "/analytics/routes/compare",
    response_model=RouteComparisonResponse,
    summary="Compare multiple CTA routes over consistent windows",
)
def compare_routes(
    service: AnalyticsService = Depends(get_analytics_service),
    routes: list[str] = Query(..., description="Repeated route identifiers to compare."),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    baseline_start_date: StartDateQuery = None,
    baseline_end_date: EndDateQuery = None,
    metric: MetricQuery = AnalyticsMetric.AVG_DAILY_RIDES,
    granularity: SeriesGranularityQuery = "day",
) -> RouteComparisonResponse:
    """Compare aligned route series and optional two-window growth/decline."""
    return _call(
        service.compare_routes,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        baseline_start_date=baseline_start_date,
        baseline_end_date=baseline_end_date,
        routes=routes,
        metric=metric,
        granularity=granularity,
    )


@router.get(
    "/analytics/network/summary",
    response_model=NetworkSummaryResponse,
    summary="Network-level ridership summary",
)
def network_summary(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
) -> NetworkSummaryResponse:
    """Summarize total and average daily network ridership."""
    return _call(
        service.network_summary,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
    )


@router.get(
    "/analytics/network/trends",
    response_model=TemporalSeriesResponse,
    summary="Network-level daily, weekly, or monthly trends",
)
def network_trends(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    granularity: SeriesGranularityQuery = "day",
    metric: MetricQuery = AnalyticsMetric.TOTAL_RIDES,
) -> TemporalSeriesResponse:
    """Return network-wide observed ridership trends."""
    return _call(
        service.network_trends,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        granularity=granularity,
        metric=metric,
    )


@router.get(
    "/analytics/network/contribution",
    response_model=NetworkContributionResponse,
    summary="Route contribution to network ridership",
)
def network_contribution(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    top: TopQuery = None,
    limit: LimitQuery = 20,
) -> NetworkContributionResponse:
    """Compute route shares and a demand distribution from observed rides."""
    return _call(
        service.network_contribution,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        limit=top if top is not None else limit,
    )


@router.get(
    "/analytics/quality/report",
    response_model=DataQualityResponse,
    summary="Historical ridership data quality and coverage",
)
def quality_report(
    service: AnalyticsService = Depends(get_analytics_service),
    dataset: DatasetQuery = AnalyticsDataset.FROZEN_RAW,
    start_date: StartDateQuery = None,
    end_date: EndDateQuery = None,
    expected_routes_source: ExpectedRoutesLiteral = Query("known_catalog"),
    sample_limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> DataQualityResponse:
    """Report missingness, duplicates, coverage, freshness, and source hash."""
    return _call(
        service.quality_report,
        dataset=dataset,
        start_date=start_date,
        end_date=end_date,
        expected_routes_source=expected_routes_source,
        sample_limit=sample_limit,
    )
