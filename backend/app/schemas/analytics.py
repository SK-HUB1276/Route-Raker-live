<<<<<<< HEAD
"""Strict response schemas for read-only historical ridership analytics."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DatasetLiteral = Literal["frozen_raw", "p2_features", "provisional_raw"]
MetricLiteral = Literal["total_rides", "avg_daily_rides"]
DirectionLiteral = Literal["asc", "desc"]
SeriesGranularityLiteral = Literal["day", "week", "month"]
PeakGranularityLiteral = Literal["day_of_week", "week", "month", "weekday_weekend"]
ExpectedRoutesLiteral = Literal["known_catalog", "observed"]
GrowthDirectionLiteral = Literal["growth", "decline", "flat", "unavailable"]


class AnalyticsModel(BaseModel):
    """Common strict model configuration for analytics responses."""

    model_config = ConfigDict(extra="forbid")


class AnalyticsFreshnessResponse(AnalyticsModel):
    """Service-date freshness computed from actual observations."""

    status: Literal["fresh", "stale", "unknown"]
    age_days: int | None
    threshold_days: int = Field(ge=0)
    as_of: date
    source_updated_at: datetime | None


class AnalyticsExclusionResponse(AnalyticsModel):
    """A route or row set excluded by an explicit policy."""

    route: str
    reason: str
    observed_days: int | None = Field(default=None, ge=0)


class AnalyticsMetaResponse(AnalyticsModel):
    """Provenance, coverage, freshness, and policy metadata for every response."""

    generated_at: datetime
    as_of: date
    source: str
    source_updated_at: datetime | None
    source_hash: str = Field(min_length=64, max_length=64)
    freshness: AnalyticsFreshnessResponse
    coverage_start: date
    coverage_end: date
    dataset: DatasetLiteral
    frozen: bool
    row_count: int = Field(ge=0)
    route_count: int = Field(ge=0)
    metric_definition: str
    exclusions: list[AnalyticsExclusionResponse]
    excluded_routes: list[AnalyticsExclusionResponse]
    limitations: list[str]


class RouteSummaryResponse(AnalyticsModel):
    """Observed ridership for one route over the selected window."""

    route: str
    observed_days: int = Field(ge=0)
    expected_days: int = Field(ge=0)
    coverage_fraction: float = Field(ge=0.0, le=1.0)
    total_rides: int = Field(ge=0)
    avg_daily_rides: float = Field(ge=0.0)
    first_date: date | None
    last_date: date | None


class RoutesResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    routes: list[RouteSummaryResponse]


class RankedRouteResponse(AnalyticsModel):
    """One deterministic rank entry."""

    rank: int = Field(ge=1)
    route: str
    value: float = Field(ge=0.0)
    observed_days: int = Field(ge=0)
    coverage_fraction: float = Field(ge=0.0, le=1.0)


class RouteRankingResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    metric: MetricLiteral
    direction: DirectionLiteral
    ranked: list[RankedRouteResponse]
    excluded_routes: list[AnalyticsExclusionResponse]


class RouteExtremesResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    metric: MetricLiteral
    highest: list[RankedRouteResponse]
    lowest: list[RankedRouteResponse]
    excluded_routes: list[AnalyticsExclusionResponse]


class TemporalPointResponse(AnalyticsModel):
    """One daily, weekly, or monthly point."""

    period_start: date
    period_end: date
    route: str | None
    rides: float = Field(ge=0.0)
    total_rides: int = Field(ge=0)
    observed_days: int = Field(ge=0)
    coverage_fraction: float = Field(ge=0.0, le=1.0)


class TemporalSeriesResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    granularity: SeriesGranularityLiteral
    metric: MetricLiteral
    series: list[TemporalPointResponse]


class DayOfWeekBucketResponse(AnalyticsModel):
    route: str
    day_of_week: int = Field(ge=0, le=6)
    day_name: str
    observed_days: int = Field(ge=0)
    total_rides: int = Field(ge=0)
    avg_daily_rides: float = Field(ge=0.0)
    value: float = Field(ge=0.0)


class DayOfWeekResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    metric: MetricLiteral
    days: list[DayOfWeekBucketResponse]


class PeakPeriodResponse(AnalyticsModel):
    rank: int = Field(ge=1)
    period: str
    label: str
    avg_daily_rides: float = Field(ge=0.0)
    observed_days: int = Field(ge=0)


class PeakPeriodsResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    granularity: PeakGranularityLiteral
    peaks: list[PeakPeriodResponse]


class WindowResponse(AnalyticsModel):
    start: date
    end: date


class GrowthResponse(AnalyticsModel):
    route: str
    baseline_value: float | None
    current_value: float | None
    change_abs: float | None
    change_pct: float | None
    direction: GrowthDirectionLiteral
    reason: str | None


class RouteComparisonResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    current_window: WindowResponse
    baseline_window: WindowResponse | None
    metric: MetricLiteral
    series: list[TemporalPointResponse]
    missing_dates: list[date]
    summary: list[RouteSummaryResponse]
    growth: list[GrowthResponse]
    excluded_routes: list[AnalyticsExclusionResponse]


class NetworkSummaryResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    network_total_rides: int = Field(ge=0)
    avg_daily_network_rides: float = Field(ge=0.0)
    observed_days: int = Field(ge=0)
    route_count: int = Field(ge=0)
    latest_date: date | None


class ContributionResponse(AnalyticsModel):
    route: str
    total_rides: int = Field(ge=0)
    share_pct: float = Field(ge=0.0, le=100.0)


class DistributionBinResponse(AnalyticsModel):
    bin_start: float = Field(ge=0.0)
    bin_end: float = Field(ge=0.0)
    route_count: int = Field(ge=0)


class NetworkContributionResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    network_total_rides: int = Field(ge=0)
    contributions: list[ContributionResponse]
    distribution: list[DistributionBinResponse]


class QualitySummaryResponse(AnalyticsModel):
    expected_route_days: int = Field(ge=0)
    observed_route_days: int = Field(ge=0)
    missing_route_day_count: int = Field(ge=0)
    coverage_fraction: float = Field(ge=0.0, le=1.0)
    missing_date_count: int = Field(ge=0)
    missing_date_count_truncated: bool
    missing_route_count: int = Field(ge=0)
    missing_route_count_truncated: bool
    duplicate_key_count: int = Field(ge=0)
    duplicate_key_count_truncated: bool
    zero_ride_count: int = Field(ge=0)
    invalid_row_count: int = Field(ge=0)


class DuplicateKeyResponse(AnalyticsModel):
    route: str
    date: date


class CoverageByRouteResponse(AnalyticsModel):
    route: str
    expected_days: int = Field(ge=0)
    observed_days: int = Field(ge=0)
    coverage_fraction: float = Field(ge=0.0, le=1.0)


class DataQualityResponse(AnalyticsModel):
    meta: AnalyticsMetaResponse
    summary: QualitySummaryResponse
    missing_dates: list[date]
    missing_routes: list[str]
    duplicate_keys: list[DuplicateKeyResponse]
    coverage_by_route: list[CoverageByRouteResponse]
    freshness: AnalyticsFreshnessResponse
    source_hash: str = Field(min_length=64, max_length=64)
=======
"""Pydantic Schemas for Network Analytics Endpoints."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from app.schemas.common import BaseModel, Field


class FrequencyItem(BaseModel):
    """Route frequency and schedule headway metrics."""
    route_id: str
    route_short_name: str
    total_trips: int
    avg_headway_min: float
    headway_std_min: float = 0.0
    headway_cv: float = 0.0
    peak_morning_trips: int = 0
    peak_evening_trips: int = 0
    off_peak_trips: int = 0
    night_trips: int = 0
    high_frequency_flag: int = 0

    # Frontend compatibility fields
    trip_count: int = 0
    avg_headway_minutes: Optional[float] = None
    min_headway_minutes: Optional[float] = None
    max_headway_minutes: Optional[float] = None
    first_departure: Optional[str] = None
    last_departure: Optional[str] = None
    service_span_hours: Optional[float] = None
    trips_per_hour: Optional[float] = None

    def __init__(self, **data: Any) -> None:
        if "total_trips" in data and "trip_count" not in data:
            data["trip_count"] = int(data["total_trips"])
        if "avg_headway_min" in data and "avg_headway_minutes" not in data:
            data["avg_headway_minutes"] = float(data["avg_headway_min"])
        super().__init__(**data)


class HourlyTripVolume(BaseModel):
    """Network-wide trip count in each 1-hour interval."""
    hour_label: str
    hour_int: int
    total_trips: int
    is_peak: bool


class ServiceStats(BaseModel):
    """Service calendar summary."""
    service_id: str
    days: List[str] = []
    trip_count: int = 0
    route_count: int = 0
    start_date: str = "20240501"
    end_date: str = "20300501"


class ServiceSpanAnalyticsResponse(list):
    """Dual response: acts as list of ServiceStats for frontend array response, while holding network span attributes."""
    def __init__(
        self,
        system_earliest_departure: str = "04:00:00",
        system_latest_departure: str = "23:59:00",
        avg_route_span_hours: float = 0.0,
        median_route_span_hours: float = 0.0,
        span_histogram: Optional[Dict[str, int]] = None,
        network_trips_by_hour: Optional[List[HourlyTripVolume]] = None,
        service_stats: Optional[List[ServiceStats]] = None,
        items: Optional[List[ServiceStats]] = None,
        **kwargs: Any,
    ) -> None:
        stats_list = items if items is not None else (service_stats or [])
        super().__init__(stats_list)
        self.system_earliest_departure = system_earliest_departure
        self.system_latest_departure = system_latest_departure
        self.avg_route_span_hours = avg_route_span_hours
        self.median_route_span_hours = median_route_span_hours
        self.span_histogram = span_histogram or {}
        self.network_trips_by_hour = network_trips_by_hour or []
        self.service_stats = stats_list
        self.schedule_derived_notice = "Values calculated strictly from scheduled departure times across all trips."
>>>>>>> origin/kishore
