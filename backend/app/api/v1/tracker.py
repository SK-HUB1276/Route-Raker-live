"""API endpoints for server-side CTA Bus Tracker v3 data."""

from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from ...core.config import Settings, get_settings
from ...schemas.tracker import (
    TrackerDirectionResponse,
    TrackerDirectionsResponse,
    TrackerPredictionResponse,
    TrackerPredictionsResponse,
    TrackerRouteResponse,
    TrackerRoutesResponse,
    TrackerStopResponse,
    TrackerStopsResponse,
    TrackerVehicleResponse,
    TrackerVehiclesResponse,
)
from ...services.cta_bus_tracker import (
    CtaBusTrackerService,
    MAX_PREDICTION_TOP,
    TrackerAuthError,
    TrackerConfigurationError,
    TrackerError,
    TrackerNotFoundError,
    TrackerRateLimitError,
    TrackerResponseError,
    TrackerTimeoutError,
    TrackerValidationError,
    get_tracker_service,
    normalize_direction,
    normalize_identifier_list,
    normalize_route_id,
    normalize_stop_id,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["tracker"])


def get_bus_tracker_service(
    settings: Settings = Depends(get_settings),
) -> CtaBusTrackerService:
    """Return the process-cached, server-side Bus Tracker connector."""
    try:
        return get_tracker_service(settings)
    except TrackerConfigurationError as exc:
        logger.warning("Tracker connector configuration is invalid")
        raise HTTPException(
            status_code=503,
            detail={
                "message": "CTA Bus Tracker is not configured in the backend environment.",
                "code": "tracker_not_configured",
            },
        ) from exc


def _http_error(exc: TrackerError) -> HTTPException:
    logger.warning("CTA Bus Tracker request failed (%s)", type(exc).__name__)
    if isinstance(exc, TrackerAuthError):
        return HTTPException(
            status_code=401,
            detail={
                "message": "CTA Bus Tracker rejected the backend credential.",
                "code": "cta_authentication_failed",
            },
        )
    if isinstance(exc, TrackerRateLimitError):
        return HTTPException(
            status_code=429,
            detail={
                "message": "CTA Bus Tracker daily transaction limit exceeded; reduce polling and try later.",
                "code": "cta_rate_limited",
            },
        )
    if isinstance(exc, TrackerNotFoundError):
        return HTTPException(
            status_code=404,
            detail={
                "message": "CTA Bus Tracker found no data for the requested parameters.",
                "code": "cta_no_data",
            },
        )
    if isinstance(exc, TrackerValidationError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, TrackerTimeoutError):
        return HTTPException(
            status_code=504,
            detail={
                "message": "CTA Bus Tracker did not respond before the backend timeout.",
                "code": "cta_upstream_timeout",
            },
        )
    if isinstance(exc, TrackerConfigurationError):
        return HTTPException(
            status_code=503,
            detail={
                "message": (
                    "CTA Bus Tracker is not configured. Set CTA_BUS_TRACKER_API_KEY "
                    "in the backend service shell; never send it from the browser."
                ),
                "code": "tracker_not_configured",
            },
        )
    if isinstance(exc, TrackerResponseError):
        return HTTPException(
            status_code=502,
            detail={
                "message": "CTA Bus Tracker returned a response the backend could not normalize.",
                "code": "cta_invalid_response",
            },
        )
    return HTTPException(
        status_code=502,
        detail={
            "message": "CTA Bus Tracker is unavailable; the backend request did not reach usable data.",
            "code": "cta_upstream_error",
        },
    )


def _call(operation: Callable[[], Any]) -> Any:
    try:
        return operation()
    except TrackerError as exc:
        raise _http_error(exc) from exc


def _validate_identifiers(
    values: Any, normalizer: Callable[[Any], str], label: str
) -> tuple[str, ...]:
    try:
        return normalize_identifier_list(values, normalizer, label)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _envelope(snapshot: Any) -> dict[str, Any]:
    return {
        "source": snapshot.source,
        "status": snapshot.status,
        "fetched_at": snapshot.fetched_at,
        "source_timestamp": snapshot.source_timestamp,
        "freshness": {
            "status": snapshot.freshness_status,
            "age_seconds": snapshot.freshness_age_seconds,
            "threshold_seconds": snapshot.freshness_threshold_seconds,
        },
        "served_from_cache": snapshot.served_from_cache,
        "cache_age_seconds": snapshot.cache_age_seconds,
        "is_live": snapshot.is_live,
    }


@router.get("/tracker/routes", response_model=TrackerRoutesResponse)
def tracker_routes(
    service: CtaBusTrackerService = Depends(get_bus_tracker_service),
) -> TrackerRoutesResponse:
    """Return the documented CTA Bus Tracker route catalog."""
    snapshot = _call(service.get_routes)
    return TrackerRoutesResponse(
        **_envelope(snapshot),
        routes=[
            TrackerRouteResponse(
                route=item.route,
                name=item.name,
                color=item.color,
                display_route=item.display_route,
            )
            for item in snapshot.items
        ],
    )


@router.get("/tracker/vehicles", response_model=TrackerVehiclesResponse)
def tracker_vehicles(
    route: list[str] = Query(..., min_length=1, description="One to ten route identifiers"),
    service: CtaBusTrackerService = Depends(get_bus_tracker_service),
) -> TrackerVehiclesResponse:
    """Return current vehicle locations for the requested route identifiers."""
    routes = _validate_identifiers(route, normalize_route_id, "route")
    snapshot = _call(lambda: service.get_vehicles(routes))
    return TrackerVehiclesResponse(
        **_envelope(snapshot),
        vehicles=[
            TrackerVehicleResponse(
                vehicle_id=item.vehicle_id,
                route=item.route,
                destination=item.destination,
                latitude=item.latitude,
                longitude=item.longitude,
                heading=item.heading,
                pattern_id=item.pattern_id,
                source_timestamp=item.source_timestamp,
                location_status=item.location_status,
                location_age_seconds=item.location_age_seconds,
                is_live=item.is_live,
                delayed=item.delayed,
                speed_mph=item.speed_mph,
                passenger_load=item.passenger_load,
                zone=item.zone,
            )
            for item in snapshot.items
        ],
    )


@router.get("/tracker/directions", response_model=TrackerDirectionsResponse)
def tracker_directions(
    route: str = Query(..., min_length=1),
    service: CtaBusTrackerService = Depends(get_bus_tracker_service),
) -> TrackerDirectionsResponse:
    """Return valid directions for one route."""
    try:
        normalized_route = normalize_route_id(route)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    snapshot = _call(lambda: service.get_directions(normalized_route))
    return TrackerDirectionsResponse(
        **_envelope(snapshot),
        directions=[
            TrackerDirectionResponse(id=item.id, name=item.name) for item in snapshot.items
        ],
    )


@router.get("/tracker/stops", response_model=TrackerStopsResponse)
def tracker_stops(
    route: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    stop_id: list[str] = Query(default_factory=list),
    service: CtaBusTrackerService = Depends(get_bus_tracker_service),
) -> TrackerStopsResponse:
    """Return stops by route/direction or by up to ten stop identifiers."""
    by_route_direction = route is not None or direction is not None
    by_stop_ids = bool(stop_id)
    if by_route_direction == by_stop_ids:
        raise HTTPException(
            status_code=422,
            detail="provide either route and direction, or stop_id values",
        )

    if by_stop_ids:
        stop_ids = _validate_identifiers(stop_id, normalize_stop_id, "stop_id")
        snapshot = _call(lambda: service.get_stops_by_ids(stop_ids))
    else:
        if route is None or direction is None:
            raise HTTPException(
                status_code=422, detail="route and direction are both required"
            )
        try:
            normalized_route = normalize_route_id(route)
            normalized_direction = normalize_direction(direction)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        snapshot = _call(
            lambda: service.get_stops(normalized_route, normalized_direction)
        )

    return TrackerStopsResponse(
        **_envelope(snapshot),
        stops=[
            TrackerStopResponse(
                stop_id=item.stop_id,
                name=item.name,
                latitude=item.latitude,
                longitude=item.longitude,
                detour_added=list(item.detour_added),
                detour_removed=list(item.detour_removed),
                ada=item.ada,
            )
            for item in snapshot.items
        ],
    )


@router.get("/tracker/predictions", response_model=TrackerPredictionsResponse)
def tracker_predictions(
    stop_id: list[str] = Query(..., min_length=1, description="One to ten stop identifiers"),
    route: list[str] = Query(default_factory=list),
    top: int | None = Query(default=None, ge=1, le=MAX_PREDICTION_TOP),
    service: CtaBusTrackerService = Depends(get_bus_tracker_service),
) -> TrackerPredictionsResponse:
    """Return arrival predictions for one or more stops."""
    stop_ids = _validate_identifiers(stop_id, normalize_stop_id, "stop_id")
    routes = _validate_identifiers(route, normalize_route_id, "route") if route else ()
    snapshot = _call(lambda: service.get_predictions(stop_ids, routes, top))
    return TrackerPredictionsResponse(
        **_envelope(snapshot),
        predictions=[
            TrackerPredictionResponse(
                stop_id=item.stop_id,
                stop_name=item.stop_name,
                vehicle_id=item.vehicle_id,
                route=item.route,
                direction=item.direction,
                destination=item.destination,
                prediction_type=item.prediction_type,
                predicted_timestamp=item.predicted_timestamp,
                generated_timestamp=item.generated_timestamp,
                minutes=item.minutes,
                delayed=item.delayed,
                dynamic_action=item.dynamic_action,
                is_canceled=item.is_canceled,
                status=item.status,
                age_seconds=item.age_seconds,
                passenger_load=item.passenger_load,
            )
            for item in snapshot.items
        ],
    )
