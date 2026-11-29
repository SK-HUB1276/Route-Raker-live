"""Strict response schemas for live CTA Bus Tracker analytics.

These models aggregate only the normalized rows produced by the verified Bus
Tracker connector. Vehicle counts are vehicle observations, never passenger
counts, and live status is based only on CTA source timestamps and freshness.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .tracker import (
    TrackerEnvelope,
    TrackerFreshnessResponse,
    TrackerPredictionResponse,
    TrackerVehicleResponse,
)

LiveRouteStatusLiteral = Literal["live", "stale", "unknown", "no_vehicles"]
FeedLiveStatusLiteral = Literal["live", "stale", "empty", "unknown"]
FeedOverallStatusLiteral = Literal["live", "partial", "stale", "empty", "unknown"]


class LiveAnalyticsModel(BaseModel):
    """Common strict model configuration for live analytics responses."""

    model_config = ConfigDict(extra="forbid")


class LiveAnalyticsEnvelope(TrackerEnvelope):
    """Tracker provenance and freshness reused by every live analytics response."""


class CountResponse(LiveAnalyticsModel):
    """One observed categorical value and its actual row count."""

    value: str
    count: int = Field(ge=0)


class LiveVehicleTotalsResponse(LiveAnalyticsModel):
    """Counts derived only from returned CTA vehicle rows."""

    requested_route_count: int = Field(ge=0)
    observed_route_count: int = Field(ge=0)
    vehicle_count: int = Field(ge=0)
    active_vehicle_count: int = Field(ge=0)
    delayed_vehicle_count: int = Field(ge=0)
    fresh_location_count: int = Field(ge=0)
    stale_location_count: int = Field(ge=0)
    unknown_location_count: int = Field(ge=0)


class LiveRouteSummaryResponse(LiveAnalyticsModel):
    """One route-level live status summary."""

    route: str
    status: LiveRouteStatusLiteral
    vehicle_count: int = Field(ge=0)
    active_vehicle_count: int = Field(ge=0)
    delayed_vehicle_count: int = Field(ge=0)
    fresh_location_count: int = Field(ge=0)
    stale_location_count: int = Field(ge=0)
    unknown_location_count: int = Field(ge=0)
    latest_source_timestamp: datetime | None
    destination_counts: list[CountResponse]
    passenger_load_counts: list[CountResponse]


class LivePredictionSummaryResponse(LiveAnalyticsModel):
    """Counts derived only from returned CTA prediction rows."""

    requested_stop_count: int = Field(ge=0)
    requested_route_count: int = Field(ge=0)
    prediction_count: int = Field(ge=0)
    arrival_prediction_count: int = Field(ge=0)
    departure_prediction_count: int = Field(ge=0)
    delayed_prediction_count: int = Field(ge=0)
    canceled_prediction_count: int = Field(ge=0)
    fresh_prediction_count: int = Field(ge=0)
    stale_prediction_count: int = Field(ge=0)
    next_arrival_minutes: float | None = Field(default=None, ge=0.0)


class LiveOverviewResponse(LiveAnalyticsModel):
    meta: LiveAnalyticsEnvelope
    totals: LiveVehicleTotalsResponse
    routes: list[LiveRouteSummaryResponse]
    prediction_summary: LivePredictionSummaryResponse | None
    limitations: list[str]


class LiveRouteAnalyticsResponse(LiveAnalyticsModel):
    meta: LiveAnalyticsEnvelope
    totals: LiveVehicleTotalsResponse
    routes: list[LiveRouteSummaryResponse]
    limitations: list[str]


class LiveRouteDistributionResponse(LiveAnalyticsModel):
    """One route's share of active CTA vehicles in the requested set."""

    route: str
    vehicle_count: int = Field(ge=0)
    active_vehicle_count: int = Field(ge=0)
    delayed_vehicle_count: int = Field(ge=0)
    share_active_pct: float = Field(ge=0.0, le=100.0)


class LiveVehicleLocationResponse(TrackerVehicleResponse):
    """A CTA vehicle point for map plotting.

    Fields are intentionally identical to the verified tracker vehicle schema so
    geographic clients receive source timestamps and freshness with each
    coordinate.
    """


class LiveVehicleDistributionResponse(LiveAnalyticsModel):
    meta: LiveAnalyticsEnvelope
    routes: list[LiveRouteDistributionResponse]
    vehicles: list[LiveVehicleLocationResponse]
    vehicle_count: int = Field(ge=0)
    vehicle_limit: int = Field(ge=1)
    vehicles_truncated: bool
    limitations: list[str]


class LiveDirectionPredictionResponse(LiveAnalyticsModel):
    """Prediction counts for one CTA direction within a stop/route group."""

    direction: str
    prediction_count: int = Field(ge=0)
    arrival_prediction_count: int = Field(ge=0)
    departure_prediction_count: int = Field(ge=0)
    delayed_prediction_count: int = Field(ge=0)
    next_arrival_minutes: float | None = Field(default=None, ge=0.0)


class LiveStopRoutePredictionResponse(LiveAnalyticsModel):
    """Arrival analytics for one observed stop and route pair."""

    stop_id: str
    stop_name: str
    route: str
    prediction_count: int = Field(ge=0)
    arrival_prediction_count: int = Field(ge=0)
    departure_prediction_count: int = Field(ge=0)
    delayed_prediction_count: int = Field(ge=0)
    canceled_prediction_count: int = Field(ge=0)
    fresh_prediction_count: int = Field(ge=0)
    stale_prediction_count: int = Field(ge=0)
    next_arrival_minutes: float | None = Field(default=None, ge=0.0)
    latest_source_timestamp: datetime | None
    directions: list[LiveDirectionPredictionResponse]


class LivePredictionAnalyticsResponse(LiveAnalyticsModel):
    meta: LiveAnalyticsEnvelope
    summary: LivePredictionSummaryResponse
    groups: list[LiveStopRoutePredictionResponse]
    predictions: list[TrackerPredictionResponse]
    limitations: list[str]


class LiveFeedCheckResponse(LiveAnalyticsModel):
    """Health and freshness of one requested CTA feed."""

    feed: Literal["vehicles", "predictions"]
    status: Literal["ok", "empty"]
    source: str
    fetched_at: datetime
    source_timestamp: datetime | None
    freshness: TrackerFreshnessResponse
    served_from_cache: bool
    cache_age_seconds: float
    item_count: int = Field(ge=0)
    is_live: bool
    live_status: FeedLiveStatusLiteral
    reason: str | None


class LiveFeedStatusResponse(LiveAnalyticsModel):
    generated_at: datetime
    overall_status: FeedOverallStatusLiteral
    live: bool
    checks: list[LiveFeedCheckResponse]
    limitations: list[str]


BestRouteEvidenceLiteral = Literal["sufficient", "insufficient", "no_vehicles"]


class LiveBestRouteEntryResponse(LiveAnalyticsModel):
    """Evidence for one route in a live vehicle observation ranking.

    Vehicle counts are CTA vehicle observations. They are not passenger counts,
    ridership, or an operational recommendation.
    """

    route: str
    rank: int | None
    evidence_status: BestRouteEvidenceLiteral
    score: float = Field(ge=0.0)
    vehicle_count: int = Field(ge=0)
    active_vehicle_count: int = Field(ge=0)
    fresh_location_count: int = Field(ge=0)
    delayed_vehicle_count: int = Field(ge=0)
    stale_location_count: int = Field(ge=0)
    unknown_location_count: int = Field(ge=0)
    latest_source_timestamp: datetime | None
    reason: str | None


class LiveBestRouteResponse(LiveAnalyticsModel):
    """Evidence-only ranking of requested routes from current CTA vehicles."""

    meta: LiveAnalyticsEnvelope
    ranking_method: str
    criteria: list[str]
    min_fresh_vehicles: int = Field(ge=1)
    ranked_routes: list[LiveBestRouteEntryResponse]
    leading_route: str | None
    leading_route_reason: str | None
    limitations: list[str]
