"""Versioned live CTA bus analytics endpoints.

These endpoints aggregate snapshots from the verified Bus Tracker connector.
They never call CTA directly, never generate vehicle positions, and never treat
vehicle counts or predictions as passenger counts.
"""

from __future__ import annotations

from typing import Annotated, Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from ...schemas.live_analytics import (
    LiveBestRouteResponse,
    LiveFeedStatusResponse,
    LiveOverviewResponse,
    LivePredictionAnalyticsResponse,
    LiveRouteAnalyticsResponse,
    LiveVehicleDistributionResponse,
)
from ...services.cta_bus_tracker import (
    MAX_IDS_PER_REQUEST,
    MAX_PREDICTION_TOP,
    normalize_route_id,
    normalize_stop_id,
)
from ...services.live_analytics_service import (
    DEFAULT_VEHICLE_LOCATIONS,
    MAX_VEHICLE_LOCATIONS,
    LiveAnalyticsService,
    LiveAnalyticsValidationError,
)
from .tracker import (
    _call as call_tracker,
    _validate_identifiers as validate_identifiers,
    get_bus_tracker_service,
)

router = APIRouter(tags=["live-analytics"])

RequiredRouteQuery = Annotated[
    list[str],
    Query(
        ...,
        min_length=1,
        description=f"One to {MAX_IDS_PER_REQUEST} CTA route identifiers; repeated or comma-separated.",
    ),
]
OptionalRouteQuery = Annotated[
    list[str],
    Query(default_factory=list, description="Optional CTA route identifiers."),
]
RequiredStopQuery = Annotated[
    list[str],
    Query(
        ...,
        min_length=1,
        description=f"One to {MAX_IDS_PER_REQUEST} numeric CTA stop identifiers.",
    ),
]
OptionalStopQuery = Annotated[
    list[str],
    Query(default_factory=list, description="Optional numeric CTA stop identifiers."),
]
TopQuery = Annotated[
    int | None,
    Query(ge=1, le=MAX_PREDICTION_TOP, description="CTA predictions per stop limit."),
]
VehicleLimitQuery = Annotated[
    int,
    Query(ge=1, le=MAX_VEHICLE_LOCATIONS, description="Maximum vehicle points returned."),
]
MinFreshQuery = Annotated[
    int,
    Query(
        ge=1,
        le=MAX_IDS_PER_REQUEST,
        description="Minimum fresh CTA vehicle observations required for a route to be ranked.",
    ),
]


def get_live_analytics_service(
    tracker: Any = Depends(get_bus_tracker_service),
) -> LiveAnalyticsService:
    """Return the stateless live analytics layer over the cached tracker connector."""
    return LiveAnalyticsService(tracker)


def _call(operation: Callable[[], Any]) -> Any:
    """Use the verified tracker error mapping and handle local validation."""
    try:
        return call_tracker(operation)
    except LiveAnalyticsValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc)},
        ) from exc


def _routes(value: Any) -> tuple[str, ...]:
    return validate_identifiers(value, normalize_route_id, "route")


def _stops(value: Any) -> tuple[str, ...]:
    return validate_identifiers(value, normalize_stop_id, "stop_id")


@router.get(
    "/live-analytics/overview",
    response_model=LiveOverviewResponse,
    summary="Live CTA bus analytics overview",
)
def live_analytics_overview(
    route: RequiredRouteQuery,
    stop_id: OptionalStopQuery,
    top: TopQuery = None,
    service: LiveAnalyticsService = Depends(get_live_analytics_service),
) -> LiveOverviewResponse:
    """Return route-level live vehicle summaries and optional prediction totals."""
    routes = _routes(route)
    stops = _stops(stop_id) if stop_id else ()
    return _call(lambda: service.overview(routes, stops, top))


@router.get(
    "/live-analytics/routes",
    response_model=LiveRouteAnalyticsResponse,
    summary="Route-wise live bus analytics",
)
def live_route_analytics(
    route: RequiredRouteQuery,
    service: LiveAnalyticsService = Depends(get_live_analytics_service),
) -> LiveRouteAnalyticsResponse:
    """Return active, delayed, and freshness counts for each requested route."""
    routes = _routes(route)
    return _call(lambda: service.route_analytics(routes))


@router.get(
    "/live-analytics/vehicles/distribution",
    response_model=LiveVehicleDistributionResponse,
    summary="Live vehicle distribution and map points",
)
def live_vehicle_distribution(
    route: RequiredRouteQuery,
    limit: VehicleLimitQuery = DEFAULT_VEHICLE_LOCATIONS,
    service: LiveAnalyticsService = Depends(get_live_analytics_service),
) -> LiveVehicleDistributionResponse:
    """Return active-vehicle shares and real CTA coordinates for map plotting."""
    routes = _routes(route)
    return _call(lambda: service.vehicle_distribution(routes, limit))


@router.get(
    "/live-analytics/predictions",
    response_model=LivePredictionAnalyticsResponse,
    summary="Arrival prediction analytics by stop and route",
)
def live_prediction_analytics(
    stop_id: RequiredStopQuery,
    route: OptionalRouteQuery,
    top: TopQuery = None,
    service: LiveAnalyticsService = Depends(get_live_analytics_service),
) -> LivePredictionAnalyticsResponse:
    """Aggregate CTA arrival/departure predictions by stop, route, and direction."""
    stops = _stops(stop_id)
    routes = _routes(route) if route else ()
    return _call(lambda: service.prediction_analytics(stops, routes, top))


@router.get(
    "/live-analytics/status",
    response_model=LiveFeedStatusResponse,
    summary="Live CTA feed health and freshness",
)
def live_feed_status(
    route: OptionalRouteQuery,
    stop_id: OptionalStopQuery,
    top: TopQuery = None,
    service: LiveAnalyticsService = Depends(get_live_analytics_service),
) -> LiveFeedStatusResponse:
    """Report health of the vehicle feed, prediction feed, or both."""
    routes = _routes(route) if route else ()
    stops = _stops(stop_id) if stop_id else ()
    if not routes and not stops:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "validation_error",
                "message": "provide route and/or stop_id to check a live feed",
            },
        )
    return _call(lambda: service.feed_status(routes, stops, top))


@router.get(
    "/live-analytics/best-route",
    response_model=LiveBestRouteResponse,
    summary="Evidence-only live route ranking",
)
def live_best_route(
    route: RequiredRouteQuery,
    min_fresh_vehicles: MinFreshQuery = 1,
    service: LiveAnalyticsService = Depends(get_live_analytics_service),
) -> LiveBestRouteResponse:
    """Rank CTA routes by live vehicle observation evidence, not by ridership.

    The response exposes the ranking rule and never presents an operational
    recommendation. Routes without enough fresh observations remain visible but
    unranked, and a tied strongest tuple produces no leading route.
    """
    routes = _routes(route)
    return _call(lambda: service.best_route(routes, min_fresh_vehicles))
