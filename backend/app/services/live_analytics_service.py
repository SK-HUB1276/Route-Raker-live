"""Aggregation service for live CTA Bus Tracker analytics.

This module never contacts CTA directly. It consumes snapshots from the
verified `CtaBusTrackerService`, groups actual returned rows, and preserves the
source timestamps and freshness computed by that connector.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Literal, Sequence

from ..schemas.live_analytics import (
    CountResponse,
    FeedOverallStatusLiteral,
    LiveAnalyticsEnvelope,
    LiveBestRouteEntryResponse,
    LiveBestRouteResponse,
    LiveDirectionPredictionResponse,
    LiveFeedCheckResponse,
    LiveFeedStatusResponse,
    LiveOverviewResponse,
    LivePredictionAnalyticsResponse,
    LivePredictionSummaryResponse,
    LiveRouteAnalyticsResponse,
    LiveRouteDistributionResponse,
    LiveRouteStatusLiteral,
    LiveRouteSummaryResponse,
    LiveStopRoutePredictionResponse,
    LiveVehicleDistributionResponse,
    LiveVehicleLocationResponse,
    LiveVehicleTotalsResponse,
)
from ..schemas.tracker import TrackerPredictionResponse
from .cta_bus_tracker import TrackerPrediction, TrackerSnapshot, TrackerVehicle

DEFAULT_VEHICLE_LOCATIONS = 200
MAX_VEHICLE_LOCATIONS = 1000

LIVE_LIMITATIONS = (
    "Vehicle counts are CTA vehicle observations and are not passenger counts.",
    "Live status uses CTA source timestamps; stale or unknown rows are never described as live.",
    "Arrival analytics uses only CTA typ=A predictions; no proximity threshold is inferred.",
    "Delay counts preserve the CTA dly field; no delay classification is inferred.",
    "Canceled predictions preserve the connector's documented CTA dyn 17/18 rule.",
    "Bus Tracker telemetry is not ridership and is never used by the model or historical analytics.",
    "CTA source timestamps are normalized from America/Chicago local time to UTC.",
)


class LiveAnalyticsValidationError(ValueError):
    """Raised when a live analytics query has no feed to inspect."""


def _envelope(snapshot: TrackerSnapshot[Any]) -> dict[str, Any]:
    """Map a tracker snapshot to the shared strict envelope fields."""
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


def _count_response(values: Sequence[str]) -> list[CountResponse]:
    counter = Counter(value for value in values)
    return [
        CountResponse(value=value, count=count)
        for value, count in sorted(counter.items(), key=lambda pair: (-pair[1], pair[0]))
    ]


def _vehicle_status(vehicles: Sequence[TrackerVehicle]) -> LiveRouteStatusLiteral:
    """Derive the least reassuring route status from actual CTA freshness."""
    if not vehicles:
        return "no_vehicles"
    if any(vehicle.location_status == "stale" for vehicle in vehicles):
        return "stale"
    if any(vehicle.location_status == "unknown" for vehicle in vehicles):
        return "unknown"
    if all(vehicle.is_live for vehicle in vehicles):
        return "live"
    return "unknown"


def _next_arrival_minutes(predictions: Sequence[TrackerPrediction]) -> float | None:
    """Return the smallest fresh CTA arrival countdown, never a fabricated value."""
    values = [
        prediction.minutes
        for prediction in predictions
        if prediction.prediction_type == "A"
        and prediction.status == "fresh"
        and prediction.minutes is not None
    ]
    return min(values) if values else None


def _vehicle_response(vehicle: TrackerVehicle) -> LiveVehicleLocationResponse:
    return LiveVehicleLocationResponse(
        vehicle_id=vehicle.vehicle_id,
        route=vehicle.route,
        destination=vehicle.destination,
        latitude=vehicle.latitude,
        longitude=vehicle.longitude,
        heading=vehicle.heading,
        pattern_id=vehicle.pattern_id,
        source_timestamp=vehicle.source_timestamp,
        location_status=vehicle.location_status,
        location_age_seconds=vehicle.location_age_seconds,
        is_live=vehicle.is_live,
        delayed=vehicle.delayed,
        speed_mph=vehicle.speed_mph,
        passenger_load=vehicle.passenger_load,
        zone=vehicle.zone,
    )


def _prediction_response(prediction: TrackerPrediction) -> TrackerPredictionResponse:
    return TrackerPredictionResponse(
        stop_id=prediction.stop_id,
        stop_name=prediction.stop_name,
        vehicle_id=prediction.vehicle_id,
        route=prediction.route,
        direction=prediction.direction,
        destination=prediction.destination,
        prediction_type=prediction.prediction_type,
        predicted_timestamp=prediction.predicted_timestamp,
        generated_timestamp=prediction.generated_timestamp,
        minutes=prediction.minutes,
        delayed=prediction.delayed,
        dynamic_action=prediction.dynamic_action,
        is_canceled=prediction.is_canceled,
        status=prediction.status,
        age_seconds=prediction.age_seconds,
        passenger_load=prediction.passenger_load,
    )


class LiveAnalyticsService:
    """Group and summarize real CTA vehicle and prediction snapshots."""

    def __init__(self, tracker: Any) -> None:
        self._tracker = tracker

    # ------------------------------------------------------------------
    # Vehicle aggregation
    # ------------------------------------------------------------------
    def _vehicles(self, routes: Sequence[str]) -> TrackerSnapshot[TrackerVehicle]:
        return self._tracker.get_vehicles(tuple(routes))

    def _route_vehicles(
        self, routes: Sequence[str], snapshot: TrackerSnapshot[TrackerVehicle]
    ) -> list[tuple[str, list[TrackerVehicle]]]:
        grouped: dict[str, list[TrackerVehicle]] = {}
        for vehicle in snapshot.items:
            grouped.setdefault(vehicle.route, []).append(vehicle)
        ordered_routes = list(dict.fromkeys((*routes, *sorted(grouped))))
        return [(route, grouped.get(route, [])) for route in ordered_routes]

    def _route_summary(self, route: str, vehicles: Sequence[TrackerVehicle]) -> LiveRouteSummaryResponse:
        timestamps = [
            vehicle.source_timestamp
            for vehicle in vehicles
            if vehicle.source_timestamp is not None
        ]
        return LiveRouteSummaryResponse(
            route=route,
            status=_vehicle_status(vehicles),
            vehicle_count=len(vehicles),
            active_vehicle_count=sum(1 for vehicle in vehicles if vehicle.is_live),
            delayed_vehicle_count=sum(1 for vehicle in vehicles if vehicle.delayed),
            fresh_location_count=sum(
                1 for vehicle in vehicles if vehicle.location_status == "fresh"
            ),
            stale_location_count=sum(
                1 for vehicle in vehicles if vehicle.location_status == "stale"
            ),
            unknown_location_count=sum(
                1 for vehicle in vehicles if vehicle.location_status == "unknown"
            ),
            latest_source_timestamp=max(timestamps) if timestamps else None,
            destination_counts=_count_response(
                [vehicle.destination for vehicle in vehicles]
            ),
            passenger_load_counts=_count_response(
                [vehicle.passenger_load or "" for vehicle in vehicles]
            ),
        )

    def _totals(
        self, routes: Sequence[str], snapshot: TrackerSnapshot[TrackerVehicle]
    ) -> LiveVehicleTotalsResponse:
        vehicles = snapshot.items
        return LiveVehicleTotalsResponse(
            requested_route_count=len(routes),
            observed_route_count=len({vehicle.route for vehicle in vehicles}),
            vehicle_count=len(vehicles),
            active_vehicle_count=sum(1 for vehicle in vehicles if vehicle.is_live),
            delayed_vehicle_count=sum(1 for vehicle in vehicles if vehicle.delayed),
            fresh_location_count=sum(
                1 for vehicle in vehicles if vehicle.location_status == "fresh"
            ),
            stale_location_count=sum(
                1 for vehicle in vehicles if vehicle.location_status == "stale"
            ),
            unknown_location_count=sum(
                1 for vehicle in vehicles if vehicle.location_status == "unknown"
            ),
        )

    def _summaries(
        self, routes: Sequence[str], snapshot: TrackerSnapshot[TrackerVehicle]
    ) -> list[LiveRouteSummaryResponse]:
        return [
            self._route_summary(route, vehicles)
            for route, vehicles in self._route_vehicles(routes, snapshot)
        ]

    # ------------------------------------------------------------------
    # Prediction aggregation
    # ------------------------------------------------------------------
    def _predictions(
        self,
        stop_ids: Sequence[str],
        routes: Sequence[str],
        top: int | None,
    ) -> TrackerSnapshot[TrackerPrediction]:
        return self._tracker.get_predictions(tuple(stop_ids), tuple(routes), top)

    def _prediction_summary(
        self,
        snapshot: TrackerSnapshot[TrackerPrediction],
        *,
        requested_stop_count: int,
        requested_route_count: int,
    ) -> LivePredictionSummaryResponse:
        predictions = snapshot.items
        return LivePredictionSummaryResponse(
            requested_stop_count=requested_stop_count,
            requested_route_count=requested_route_count,
            prediction_count=len(predictions),
            arrival_prediction_count=sum(
                1 for item in predictions if item.prediction_type == "A"
            ),
            departure_prediction_count=sum(
                1 for item in predictions if item.prediction_type == "D"
            ),
            delayed_prediction_count=sum(1 for item in predictions if item.delayed),
            canceled_prediction_count=sum(1 for item in predictions if item.is_canceled),
            fresh_prediction_count=sum(1 for item in predictions if item.status == "fresh"),
            stale_prediction_count=sum(1 for item in predictions if item.status == "stale"),
            next_arrival_minutes=_next_arrival_minutes(predictions),
        )

    def _direction_groups(
        self, predictions: Sequence[TrackerPrediction]
    ) -> list[LiveDirectionPredictionResponse]:
        grouped: dict[str, list[TrackerPrediction]] = {}
        for prediction in predictions:
            grouped.setdefault(prediction.direction, []).append(prediction)
        return [
            LiveDirectionPredictionResponse(
                direction=direction,
                prediction_count=len(items),
                arrival_prediction_count=sum(
                    1 for item in items if item.prediction_type == "A"
                ),
                departure_prediction_count=sum(
                    1 for item in items if item.prediction_type == "D"
                ),
                delayed_prediction_count=sum(1 for item in items if item.delayed),
                next_arrival_minutes=_next_arrival_minutes(items),
            )
            for direction, items in sorted(grouped.items())
        ]

    def _prediction_groups(
        self, snapshot: TrackerSnapshot[TrackerPrediction]
    ) -> list[LiveStopRoutePredictionResponse]:
        grouped: dict[tuple[str, str], list[TrackerPrediction]] = {}
        for prediction in snapshot.items:
            grouped.setdefault((prediction.stop_id, prediction.route), []).append(prediction)
        groups: list[LiveStopRoutePredictionResponse] = []
        for (stop_id, route), items in sorted(grouped.items()):
            timestamps = [item.generated_timestamp for item in items]
            groups.append(
                LiveStopRoutePredictionResponse(
                    stop_id=stop_id,
                    stop_name=items[0].stop_name,
                    route=route,
                    prediction_count=len(items),
                    arrival_prediction_count=sum(
                        1 for item in items if item.prediction_type == "A"
                    ),
                    departure_prediction_count=sum(
                        1 for item in items if item.prediction_type == "D"
                    ),
                    delayed_prediction_count=sum(1 for item in items if item.delayed),
                    canceled_prediction_count=sum(1 for item in items if item.is_canceled),
                    fresh_prediction_count=sum(1 for item in items if item.status == "fresh"),
                    stale_prediction_count=sum(1 for item in items if item.status == "stale"),
                    next_arrival_minutes=_next_arrival_minutes(items),
                    latest_source_timestamp=max(timestamps) if timestamps else None,
                    directions=self._direction_groups(items),
                )
            )
        return groups

    # ------------------------------------------------------------------
    # Feed status
    # ------------------------------------------------------------------
    def _feed_check(
        self,
        feed: Literal["vehicles", "predictions"],
        snapshot: TrackerSnapshot[Any],
    ) -> LiveFeedCheckResponse:
        if snapshot.status == "empty" or not snapshot.items:
            live_status: FeedLiveStatusLiteral = "empty"
            reason = "CTA returned no data for the requested parameters."
        elif snapshot.is_live:
            live_status = "live"
            reason = None
        elif snapshot.freshness_status == "stale":
            live_status = "stale"
            reason = "The newest CTA source timestamp is older than the freshness threshold."
        else:
            live_status = "unknown"
            reason = "CTA did not provide a usable source timestamp for this feed."

        return LiveFeedCheckResponse(
            feed=feed,
            status=snapshot.status,
            source=snapshot.source,
            fetched_at=snapshot.fetched_at,
            source_timestamp=snapshot.source_timestamp,
            freshness={
                "status": snapshot.freshness_status,
                "age_seconds": snapshot.freshness_age_seconds,
                "threshold_seconds": snapshot.freshness_threshold_seconds,
            },
            served_from_cache=snapshot.served_from_cache,
            cache_age_seconds=snapshot.cache_age_seconds,
            item_count=len(snapshot.items),
            is_live=snapshot.is_live,
            live_status=live_status,
            reason=reason,
        )

    def _overall_status(
        self, checks: Sequence[LiveFeedCheckResponse]
    ) -> FeedOverallStatusLiteral:
        statuses = {check.live_status for check in checks}
        if statuses == {"live"}:
            return "live"
        if statuses == {"empty"}:
            return "empty"
        if statuses == {"stale"}:
            return "stale"
        if statuses == {"unknown"}:
            return "unknown"
        return "partial"

    # ------------------------------------------------------------------
    # Public endpoint operations
    # ------------------------------------------------------------------
    def overview(
        self,
        routes: Sequence[str],
        stop_ids: Sequence[str] = (),
        top: int | None = None,
    ) -> LiveOverviewResponse:
        vehicle_snapshot = self._vehicles(routes)
        prediction_summary: LivePredictionSummaryResponse | None = None
        if stop_ids:
            prediction_snapshot = self._predictions(stop_ids, routes, top)
            prediction_summary = self._prediction_summary(
                prediction_snapshot,
                requested_stop_count=len(stop_ids),
                requested_route_count=len(routes),
            )
        return LiveOverviewResponse(
            meta=LiveAnalyticsEnvelope(**_envelope(vehicle_snapshot)),
            totals=self._totals(routes, vehicle_snapshot),
            routes=self._summaries(routes, vehicle_snapshot),
            prediction_summary=prediction_summary,
            limitations=list(LIVE_LIMITATIONS),
        )

    def route_analytics(self, routes: Sequence[str]) -> LiveRouteAnalyticsResponse:
        snapshot = self._vehicles(routes)
        return LiveRouteAnalyticsResponse(
            meta=LiveAnalyticsEnvelope(**_envelope(snapshot)),
            totals=self._totals(routes, snapshot),
            routes=self._summaries(routes, snapshot),
            limitations=list(LIVE_LIMITATIONS),
        )

    def vehicle_distribution(
        self, routes: Sequence[str], limit: int = DEFAULT_VEHICLE_LOCATIONS
    ) -> LiveVehicleDistributionResponse:
        bounded_limit = min(max(1, limit), MAX_VEHICLE_LOCATIONS)
        snapshot = self._vehicles(routes)
        summaries = self._summaries(routes, snapshot)
        total_active = sum(summary.active_vehicle_count for summary in summaries)
        distribution = [
            LiveRouteDistributionResponse(
                route=summary.route,
                vehicle_count=summary.vehicle_count,
                active_vehicle_count=summary.active_vehicle_count,
                delayed_vehicle_count=summary.delayed_vehicle_count,
                share_active_pct=(
                    round(100.0 * summary.active_vehicle_count / total_active, 2)
                    if total_active
                    else 0.0
                ),
            )
            for summary in summaries
        ]
        ordered_vehicles = sorted(snapshot.items, key=lambda item: (item.route, item.vehicle_id))
        return LiveVehicleDistributionResponse(
            meta=LiveAnalyticsEnvelope(**_envelope(snapshot)),
            routes=distribution,
            vehicles=[_vehicle_response(item) for item in ordered_vehicles[:bounded_limit]],
            vehicle_count=len(ordered_vehicles),
            vehicle_limit=bounded_limit,
            vehicles_truncated=len(ordered_vehicles) > bounded_limit,
            limitations=[
                *LIVE_LIMITATIONS,
                "Active-vehicle shares use only fresh CTA vehicles as the denominator.",
            ],
        )

    def prediction_analytics(
        self,
        stop_ids: Sequence[str],
        routes: Sequence[str],
        top: int | None = None,
    ) -> LivePredictionAnalyticsResponse:
        snapshot = self._predictions(stop_ids, routes, top)
        return LivePredictionAnalyticsResponse(
            meta=LiveAnalyticsEnvelope(**_envelope(snapshot)),
            summary=self._prediction_summary(
                snapshot,
                requested_stop_count=len(stop_ids),
                requested_route_count=len(routes),
            ),
            groups=self._prediction_groups(snapshot),
            predictions=[_prediction_response(item) for item in snapshot.items],
            limitations=[
                *LIVE_LIMITATIONS,
                "next_arrival_minutes is omitted when no fresh CTA typ=A countdown is available.",
            ],
        )

    def feed_status(
        self,
        routes: Sequence[str],
        stop_ids: Sequence[str],
        top: int | None = None,
    ) -> LiveFeedStatusResponse:
        if not routes and not stop_ids:
            raise LiveAnalyticsValidationError("provide route and/or stop_id to check a live feed")
        checks: list[LiveFeedCheckResponse] = []
        if routes:
            checks.append(self._feed_check("vehicles", self._vehicles(routes)))
        if stop_ids:
            # Feed health is stop-based; route filters belong to prediction analytics.
            checks.append(
                self._feed_check(
                    "predictions", self._predictions(stop_ids, (), top)
                )
            )
        overall = self._overall_status(checks)
        return LiveFeedStatusResponse(
            generated_at=datetime.now(timezone.utc),
            overall_status=overall,
            live=overall == "live",
            checks=checks,
            limitations=[
                *LIVE_LIMITATIONS,
                "Feed status checks only the feeds explicitly requested by route or stop_id.",
            ],
        )

    def best_route(
        self,
        routes: Sequence[str],
        min_fresh_vehicles: int = 1,
    ) -> LiveBestRouteResponse:
        """Rank requested routes by the strength of live vehicle evidence only.

        This is deliberately not a recommendation. A route leads only when it has
        a unique strongest evidence tuple; otherwise ``leading_route`` is null.
        """
        if not routes:
            raise LiveAnalyticsValidationError("provide at least one route to rank")
        bounded_minimum = max(1, int(min_fresh_vehicles))
        snapshot = self._vehicles(routes)
        summaries = self._summaries(routes, snapshot)

        entries: list[tuple[tuple[int, int, int, int], LiveBestRouteEntryResponse]] = []
        unranked: list[LiveBestRouteEntryResponse] = []
        for summary in summaries:
            if summary.vehicle_count == 0:
                unranked.append(
                    LiveBestRouteEntryResponse(
                        route=summary.route,
                        rank=None,
                        evidence_status="no_vehicles",
                        score=0.0,
                        vehicle_count=0,
                        active_vehicle_count=0,
                        fresh_location_count=0,
                        delayed_vehicle_count=0,
                        stale_location_count=0,
                        unknown_location_count=0,
                        latest_source_timestamp=None,
                        reason="CTA returned no vehicle observation for this route.",
                    )
                )
                continue
            if summary.fresh_location_count < bounded_minimum:
                unranked.append(
                    LiveBestRouteEntryResponse(
                        route=summary.route,
                        rank=None,
                        evidence_status="insufficient",
                        score=float(summary.fresh_location_count),
                        vehicle_count=summary.vehicle_count,
                        active_vehicle_count=summary.active_vehicle_count,
                        fresh_location_count=summary.fresh_location_count,
                        delayed_vehicle_count=summary.delayed_vehicle_count,
                        stale_location_count=summary.stale_location_count,
                        unknown_location_count=summary.unknown_location_count,
                        latest_source_timestamp=summary.latest_source_timestamp,
                        reason=(
                            f"only {summary.fresh_location_count} fresh CTA vehicle location(s); "
                            f"{bounded_minimum} required"
                        ),
                    )
                )
                continue
            key = (
                summary.fresh_location_count,
                summary.active_vehicle_count,
                -summary.delayed_vehicle_count,
                summary.vehicle_count,
            )
            entries.append(
                (
                    key,
                    LiveBestRouteEntryResponse(
                        route=summary.route,
                        rank=None,
                        evidence_status="sufficient",
                        score=float(summary.fresh_location_count),
                        vehicle_count=summary.vehicle_count,
                        active_vehicle_count=summary.active_vehicle_count,
                        fresh_location_count=summary.fresh_location_count,
                        delayed_vehicle_count=summary.delayed_vehicle_count,
                        stale_location_count=summary.stale_location_count,
                        unknown_location_count=summary.unknown_location_count,
                        latest_source_timestamp=summary.latest_source_timestamp,
                        reason=None,
                    ),
                )
            )

        entries.sort(key=lambda item: item[0], reverse=True)
        ranked: list[LiveBestRouteEntryResponse] = []
        previous_key: tuple[int, int, int, int] | None = None
        previous_rank = 0
        for position, (key, entry) in enumerate(entries, start=1):
            rank = previous_rank if key == previous_key else position
            entry.rank = rank
            ranked.append(entry)
            previous_key, previous_rank = key, rank
        ordered = [*ranked, *unranked]

        leading_route: str | None = None
        leading_reason: str | None = None
        if not ranked:
            leading_reason = "No requested route met the minimum fresh-vehicle evidence threshold."
        elif len(ranked) > 1 and entries[0][0] == entries[1][0]:
            leading_reason = "The strongest live evidence is tied; no route is identified as leading."
        else:
            leading_route = ranked[0].route
            leading_reason = (
                "Unique strongest live vehicle observation tuple among sufficient routes; "
                "this is not a service-quality or passenger-demand claim."
            )

        return LiveBestRouteResponse(
            meta=LiveAnalyticsEnvelope(**_envelope(snapshot)),
            ranking_method="deterministic_live_vehicle_evidence_rank_v1",
            criteria=[
                "Primary: number of CTA vehicles with fresh reported locations.",
                "Tie-breaks: active vehicle count, fewer delayed vehicles, then total observed vehicles.",
                f"Routes below {bounded_minimum} fresh vehicle observation(s) are unranked.",
                "Vehicle observations are not passenger counts, ridership, or service-quality measures.",
                "This ranking is evidence for review only and is not an operational recommendation.",
            ],
            min_fresh_vehicles=bounded_minimum,
            ranked_routes=ordered,
            leading_route=leading_route,
            leading_route_reason=leading_reason,
            limitations=[
                *LIVE_LIMITATIONS,
                "Historical ridership is not combined with live telemetry in this ranking.",
                "CTA source timestamps are shown as UTC values normalized from America/Chicago local time.",
            ],
        )
