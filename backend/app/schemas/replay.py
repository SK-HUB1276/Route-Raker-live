"""Strict schemas for read-only historical CTA ridership replay.

Replay frames contain observed daily passenger ridership only. No bus GPS,
hourly ridership, imputed value, interpolated value, or zero-filled observation
is represented by these models.
"""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .analytics import (
    AnalyticsMetaResponse,
    DatasetLiteral,
    MetricLiteral,
    NetworkSummaryResponse,
    RouteComparisonResponse,
    RoutesResponse,
    SeriesGranularityLiteral,
    WindowResponse,
)

ReplaySpeedLiteral = Literal[0.5, 1.0, 2.0, 4.0, 8.0]
ReplayActionLiteral = Literal["start", "pause", "resume", "reset", "seek", "speed", "advance"]
ReplayStatusLiteral = Literal["idle", "playing", "paused", "completed"]


class ReplayModel(BaseModel):
    """Common strict model configuration for replay requests and responses."""

    model_config = ConfigDict(extra="forbid")


class ReplaySessionCreateRequest(ReplayModel):
    """Create a process-local replay session over an inclusive date window."""

    dataset: DatasetLiteral = "frozen_raw"
    date: Date | None = Field(
        default=None,
        description="Single replay date; mutually exclusive with start_date/end_date.",
    )
    start_date: Date | None = Field(default=None, description="Inclusive ISO start date.")
    end_date: Date | None = Field(default=None, description="Inclusive ISO end date.")
    routes: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Repeated route identifiers; strings such as X9 are preserved.",
    )
    metric: MetricLiteral = "avg_daily_rides"
    speed: ReplaySpeedLiteral = 1.0

    @model_validator(mode="after")
    def resolve_single_date(self) -> "ReplaySessionCreateRequest":
        if self.date is not None:
            if self.start_date is not None or self.end_date is not None:
                raise ValueError("date is mutually exclusive with start_date and end_date")
            self.start_date = self.date
            self.end_date = self.date
        elif (
            self.start_date is not None
            and self.end_date is not None
            and self.start_date > self.end_date
        ):
            raise ValueError("start_date must be on or before end_date")
        return self


class ReplayControlRequest(ReplayModel):
    """One explicit replay control action.

    Only fields relevant to the selected action are accepted. `advance` moves
    zero dates when `steps=0`; otherwise it moves
    `max(1, ceil(steps * speed))` calendar dates while playing.
    """

    action: ReplayActionLiteral
    date: Date | None = None
    speed: ReplaySpeedLiteral | None = None
    steps: int | None = Field(default=None, ge=0, le=10000)

    @model_validator(mode="after")
    def validate_action_fields(self) -> "ReplayControlRequest":
        if self.action == "seek":
            if self.date is None:
                raise ValueError("date is required for seek")
            if self.speed is not None or self.steps is not None:
                raise ValueError("seek accepts only date")
        elif self.action == "speed":
            if self.speed is None:
                raise ValueError("speed is required for speed")
            if self.date is not None or self.steps is not None:
                raise ValueError("speed accepts only speed")
        elif self.action == "advance":
            if self.date is not None or self.speed is not None:
                raise ValueError("advance accepts only steps")
        elif self.date is not None or self.speed is not None or self.steps is not None:
            raise ValueError(f"{self.action} accepts no additional fields")
        return self


class ReplayComparisonRequest(ReplayModel):
    """Compare two explicit historical windows using real daily observations."""

    dataset: DatasetLiteral = "frozen_raw"
    routes: list[str] = Field(min_length=1, max_length=50)
    current_start_date: Date
    current_end_date: Date
    baseline_start_date: Date
    baseline_end_date: Date
    metric: MetricLiteral = "avg_daily_rides"
    granularity: SeriesGranularityLiteral = "day"

    @model_validator(mode="after")
    def validate_windows(self) -> "ReplayComparisonRequest":
        if self.current_start_date > self.current_end_date:
            raise ValueError("current_start_date must be on or before current_end_date")
        if self.baseline_start_date > self.baseline_end_date:
            raise ValueError("baseline_start_date must be on or before baseline_end_date")
        if self.baseline_end_date >= self.current_start_date:
            raise ValueError("baseline window must end before the current window starts")
        return self


class ReplayRouteFrameResponse(ReplayModel):
    """Observed daily rides for one route at one calendar date."""

    route: str
    rides: int | None = Field(default=None, ge=0)
    avg_daily_rides: float | None = Field(default=None, ge=0.0)
    observed: bool
    reason: str | None = None


class ReplayNetworkFrameResponse(ReplayModel):
    """Network-wide ridership observed on one calendar date."""

    network_total_rides: int = Field(ge=0)
    avg_daily_network_rides: float = Field(ge=0.0)
    observed_days: int = Field(ge=1)
    route_count: int = Field(ge=0)
    latest_date: Date | None


class ReplayFrameResponse(ReplayModel):
    """One chronological replay frame; null values are never zero-filled."""

    session_id: str
    date: Date
    position: int = Field(ge=0)
    session_status: ReplayStatusLiteral
    missing_date: bool
    network: ReplayNetworkFrameResponse | None
    routes: list[ReplayRouteFrameResponse]
    missing_routes: list[str]
    limitations: list[str]
    meta: AnalyticsMetaResponse


class ReplaySessionStateResponse(ReplayModel):
    """Current playback position and controls for one replay session."""

    session_id: str
    status: ReplayStatusLiteral
    dataset: DatasetLiteral
    window: WindowResponse
    routes: list[str]
    metric: MetricLiteral
    speed: ReplaySpeedLiteral
    position: int = Field(ge=0)
    timeline_length: int = Field(ge=1)
    current_date: Date | None
    created_at: datetime
    updated_at: datetime
    limitations: list[str]
    meta: AnalyticsMetaResponse


class ReplayStatisticsResponse(ReplayModel):
    """Route-level and network-level statistics over the session window."""

    session_id: str
    window: WindowResponse
    routes: RoutesResponse
    network: NetworkSummaryResponse
    missing_dates: list[Date]
    limitations: list[str]


class ReplayComparisonResponse(ReplayModel):
    """Aligned route comparison plus unfiltered network totals for both windows."""

    dataset: DatasetLiteral
    metric: MetricLiteral
    current_window: WindowResponse
    baseline_window: WindowResponse
    routes: RouteComparisonResponse
    network_current: NetworkSummaryResponse
    network_baseline: NetworkSummaryResponse
    limitations: list[str]
