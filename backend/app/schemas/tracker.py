"""Stable response schemas for CTA Bus Tracker v3 endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TrackerFreshnessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["fresh", "stale", "unknown"]
    age_seconds: int | None
    threshold_seconds: int


class TrackerEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    status: Literal["ok", "empty"]
    fetched_at: datetime
    source_timestamp: datetime | None
    freshness: TrackerFreshnessResponse
    served_from_cache: bool
    cache_age_seconds: float
    is_live: bool


class TrackerRouteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    route: str
    name: str
    color: str
    display_route: str


class TrackerDirectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str


class TrackerStopResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stop_id: str
    name: str
    latitude: float
    longitude: float
    detour_added: list[str]
    detour_removed: list[str]
    ada: bool | None


class TrackerVehicleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_id: str
    route: str
    destination: str
    latitude: float
    longitude: float
    heading: int | None
    pattern_id: int | None
    source_timestamp: datetime | None
    location_status: Literal["fresh", "stale", "unknown"]
    location_age_seconds: int | None
    is_live: bool
    delayed: bool
    speed_mph: int | None
    passenger_load: str | None
    zone: str | None


class TrackerPredictionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stop_id: str
    stop_name: str
    vehicle_id: str
    route: str
    direction: str
    destination: str
    prediction_type: Literal["A", "D"]
    predicted_timestamp: datetime
    generated_timestamp: datetime
    minutes: float | None
    delayed: bool
    dynamic_action: int | None
    is_canceled: bool
    status: Literal["fresh", "stale"]
    age_seconds: int
    passenger_load: str | None


class TrackerRoutesResponse(TrackerEnvelope):
    routes: list[TrackerRouteResponse]
    route_count: int = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def check_items(cls, values: Any) -> Any:
        return _check_items(values, "routes", "route_count")


class TrackerDirectionsResponse(TrackerEnvelope):
    directions: list[TrackerDirectionResponse]
    direction_count: int = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def check_items(cls, values: Any) -> Any:
        return _check_items(values, "directions", "direction_count")


class TrackerStopsResponse(TrackerEnvelope):
    stops: list[TrackerStopResponse]
    stop_count: int = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def check_items(cls, values: Any) -> Any:
        return _check_items(values, "stops", "stop_count")


class TrackerVehiclesResponse(TrackerEnvelope):
    vehicles: list[TrackerVehicleResponse]
    vehicle_count: int = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def check_items(cls, values: Any) -> Any:
        return _check_items(values, "vehicles", "vehicle_count")


class TrackerPredictionsResponse(TrackerEnvelope):
    predictions: list[TrackerPredictionResponse]
    prediction_count: int = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def check_items(cls, values: Any) -> Any:
        return _check_items(values, "predictions", "prediction_count")


def _check_items(values: Any, items_key: str, count_key: str) -> Any:
    if not isinstance(values, dict):
        return values
    items = values.get(items_key, [])
    status = values.get("status")
    if status == "empty" and items:
        raise ValueError(f"an empty tracker response must not contain {items_key}")
    if status == "ok" and not items:
        raise ValueError(f"an ok tracker response must contain {items_key}")
    values[count_key] = len(items)
    return values
