"""Controlled Bus Tracker snapshots for live analytics tests.

These fakes never contact CTA. They are shaped from the documented CTA fields
already normalized by the verified connector.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from app.services.cta_bus_tracker import (
    TrackerPrediction,
    TrackerSnapshot,
    TrackerVehicle,
)

FETCHED_AT = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
SOURCE_TIMESTAMP = datetime(2026, 11, 28, 11, 59, 30, tzinfo=timezone.utc)
STALE_TIMESTAMP = datetime(2026, 11, 28, 11, 45, 0, tzinfo=timezone.utc)


def vehicle(
    vehicle_id: str,
    route: str,
    *,
    fresh: bool = True,
    delayed: bool = False,
    passenger_load: str | None = "EMPTY",
) -> TrackerVehicle:
    timestamp = SOURCE_TIMESTAMP if fresh else STALE_TIMESTAMP
    return TrackerVehicle(
        vehicle_id=vehicle_id,
        route=route,
        destination="Downtown",
        latitude=41.88,
        longitude=-87.62,
        heading=90,
        pattern_id=123,
        source_timestamp=timestamp,
        location_status="fresh" if fresh else "stale",
        location_age_seconds=30 if fresh else 900,
        is_live=fresh,
        delayed=delayed,
        speed_mph=12,
        passenger_load=passenger_load,
        zone=None,
    )


def unknown_vehicle() -> TrackerVehicle:
    return replace(
        vehicle("1003", "1"),
        source_timestamp=None,
        location_status="unknown",
        location_age_seconds=None,
        is_live=False,
    )


def prediction(
    stop_id: str,
    route: str,
    direction: str,
    prediction_type: str,
    *,
    minutes: float | None,
    generated: datetime = SOURCE_TIMESTAMP,
    delayed: bool = False,
    dynamic_action: int | None = None,
) -> TrackerPrediction:
    fresh = (FETCHED_AT - generated).total_seconds() <= 120
    return TrackerPrediction(
        stop_id=stop_id,
        stop_name="Michigan & Madison",
        vehicle_id="1001",
        route=route,
        direction=direction,
        destination="Downtown",
        prediction_type=prediction_type,  # type: ignore[arg-type]
        predicted_timestamp=generated,
        generated_timestamp=generated,
        minutes=minutes,
        delayed=delayed,
        dynamic_action=dynamic_action,
        is_canceled=dynamic_action in {17, 18},
        status="fresh" if fresh else "stale",
        age_seconds=30 if fresh else 900,
        passenger_load="EMPTY",
    )


def snapshot(items: tuple[Any, ...], *, status: str = "ok") -> TrackerSnapshot[Any]:
    source_timestamp = None
    if items:
        timestamps = [
            getattr(item, "source_timestamp", None)
            or getattr(item, "generated_timestamp", None)
            for item in items
        ]
        known = [item for item in timestamps if item is not None]
        source_timestamp = max(known) if known else None
    statuses = [
        getattr(item, "location_status", None) or getattr(item, "status", None)
        for item in items
    ]
    if not statuses:
        freshness = "unknown"
    elif "stale" in statuses:
        freshness = "stale"
    elif "unknown" in statuses:
        freshness = "unknown"
    else:
        freshness = "fresh"
    is_live = bool(items) and status == "ok" and freshness == "fresh"
    return TrackerSnapshot(
        source="cta_bus_tracker_v3",
        status=status,  # type: ignore[arg-type]
        fetched_at=FETCHED_AT,
        source_timestamp=source_timestamp,
        freshness_status=freshness,  # type: ignore[arg-type]
        freshness_age_seconds=30 if freshness == "fresh" else (900 if items else None),
        freshness_threshold_seconds=120,
        served_from_cache=False,
        cache_age_seconds=0.0,
        is_live=is_live,
        items=items,
    )


def vehicles_snapshot() -> TrackerSnapshot[TrackerVehicle]:
    return snapshot(
        (
            vehicle("1001", "1"),
            vehicle("1002", "1", fresh=False, delayed=True),
            vehicle("1004", "X9", delayed=True),
        )
    )


def predictions_snapshot() -> TrackerSnapshot[TrackerPrediction]:
    return snapshot(
        (
            prediction("123", "1", "Eastbound", "A", minutes=5.0),
            prediction(
                "123",
                "1",
                "Eastbound",
                "A",
                minutes=3.0,
                delayed=True,
                dynamic_action=18,
            ),
            prediction("123", "1", "Eastbound", "D", minutes=None),
            prediction(
                "456",
                "X9",
                "Westbound",
                "A",
                minutes=2.0,
                generated=STALE_TIMESTAMP,
            ),
        )
    )


class FakeTrackerService:
    """Record connector calls and return prepared snapshots or errors."""

    def __init__(
        self,
        *,
        vehicles: TrackerSnapshot[Any] | None = None,
        predictions: TrackerSnapshot[Any] | None = None,
        vehicle_error: Exception | None = None,
        prediction_error: Exception | None = None,
    ) -> None:
        self.vehicles = (
            vehicles if vehicles is not None else snapshot((), status="empty")
        )
        self.predictions = (
            predictions if predictions is not None else snapshot((), status="empty")
        )
        self.vehicle_error = vehicle_error
        self.prediction_error = prediction_error
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def get_vehicles(self, routes: Any) -> TrackerSnapshot[Any]:
        self.calls.append(("get_vehicles", (routes,)))
        if self.vehicle_error is not None:
            raise self.vehicle_error
        return self.vehicles

    def get_predictions(
        self, stop_ids: Any, routes: Any, top: Any
    ) -> TrackerSnapshot[Any]:
        self.calls.append(("get_predictions", (stop_ids, routes, top)))
        if self.prediction_error is not None:
            raise self.prediction_error
        return self.predictions
