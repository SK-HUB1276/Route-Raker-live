<<<<<<< HEAD
"""Strict schemas for data-driven CTA route optimization scenarios.

All ridership values come from Phase 3 historical analytics. Schedule values
come only from the verified GTFS-derived service CSV. No vehicle telemetry,
passenger capacity, travel time, cost, or predicted ridership response is
represented here.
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
    RouteSummaryResponse,
    WindowResponse,
)

OptimizationDemandBandLiteral = Literal["high_demand", "low_demand", "typical", "unavailable"]
ScheduleAvailabilityLiteral = Literal["available", "unavailable"]
ServiceGapSignalLiteral = Literal[
    "high_demand_low_scheduled_trips",
    "high_utilization_low_frequency",
    "none",
    "unavailable",
]
ScenarioStatusLiteral = Literal["simulated", "insufficient_schedule_data"]


class OptimizationModel(BaseModel):
    """Common strict model configuration for optimization payloads."""

    model_config = ConfigDict(extra="forbid")


class OptimizationWindowRequestMixin(OptimizationModel):
    """Shared inclusive-window fields for optimization requests."""

    dataset: DatasetLiteral = "frozen_raw"
    date: Date | None = Field(
        default=None,
        description="Single evaluation date; mutually exclusive with start_date/end_date.",
    )
    start_date: Date | None = Field(default=None, description="Inclusive ISO start date.")
    end_date: Date | None = Field(default=None, description="Inclusive ISO end date.")
    metric: MetricLiteral = "avg_daily_rides"


class ScheduleProvenanceResponse(OptimizationModel):
    """Provenance for the verified GTFS-derived schedule source."""

    source: str
    source_hash: str = Field(min_length=64, max_length=64)
    manifest_hash: str = Field(min_length=64, max_length=64)
    manifest_verified: bool
    loaded_at: datetime
    coverage_start: Date | None
    coverage_end: Date | None
    row_count: int = Field(ge=0)
    source_snapshots: list[str]
    limitations: list[str]


class ScheduledServiceMetricsResponse(OptimizationModel):
    """Observed schedule metrics for the selected route and window."""

    availability: ScheduleAvailabilityLiteral
    observation_days: int = Field(ge=0)
    expected_days: int = Field(ge=0)
    avg_scheduled_trips: float | None = Field(default=None, ge=0.0)
    avg_scheduled_service_hours: float | None = Field(default=None, ge=0.0)
    source_snapshots: list[str]
    reason: str | None = None


class DemandServiceComparisonResponse(OptimizationModel):
    """Ridership-to-schedule ratio computed only on aligned real dates."""

    availability: ScheduleAvailabilityLiteral
    aligned_days: int = Field(ge=0)
    avg_daily_rides: float | None = Field(default=None, ge=0.0)
    avg_scheduled_trips: float | None = Field(default=None, ge=0.0)
    rides_per_scheduled_trip: float | None = Field(default=None, ge=0.0)
    reason: str | None = None


class OptimizationSummaryResponse(OptimizationModel):
    """Route-level optimization summary for one real CTA route."""

    route: str
    window: WindowResponse
    dataset: DatasetLiteral
    metric: MetricLiteral
    status: Literal["ready", "insufficient_data"]
    demand: RouteSummaryResponse | None
    demand_score: float | None = Field(default=None, ge=0.0, le=100.0)
    demand_band: OptimizationDemandBandLiteral
    forecast_route_supported: bool
    schedule: ScheduledServiceMetricsResponse
    service_comparison: DemandServiceComparisonResponse
    service_gap_signal: ServiceGapSignalLiteral
    assumptions: list[str]
    limitations: list[str]
    schedule_provenance: ScheduleProvenanceResponse
    meta: AnalyticsMetaResponse


class OptimizationDemandBandEntryResponse(OptimizationModel):
    """One route's observed demand percentile and band."""

    route: str
    observed_days: int = Field(ge=0)
    total_rides: int = Field(ge=0)
    avg_daily_rides: float = Field(ge=0.0)
    demand_score: float = Field(ge=0.0, le=100.0)
    demand_band: OptimizationDemandBandLiteral


class OptimizationDemandBandsResponse(OptimizationModel):
    """High-, low-, and typical-demand routes from real ridership only."""

    window: WindowResponse
    dataset: DatasetLiteral
    metric: MetricLiteral
    high_demand: list[OptimizationDemandBandEntryResponse]
    low_demand: list[OptimizationDemandBandEntryResponse]
    typical: list[OptimizationDemandBandEntryResponse]
    assumptions: list[str]
    limitations: list[str]
    meta: AnalyticsMetaResponse


class OptimizationOpportunityResponse(OptimizationModel):
    """One ranked, descriptive optimization candidate."""

    rank: int = Field(ge=1)
    route: str
    opportunity_score: float = Field(ge=0.0, le=100.0)
    demand_score: float | None = Field(default=None, ge=0.0, le=100.0)
    demand_band: OptimizationDemandBandLiteral
    avg_daily_rides: float | None = Field(default=None, ge=0.0)
    avg_scheduled_trips: float | None = Field(default=None, ge=0.0)
    rides_per_scheduled_trip: float | None = Field(default=None, ge=0.0)
    service_gap_signal: ServiceGapSignalLiteral
    reason: str


class OptimizationOpportunitiesResponse(OptimizationModel):
    """Ranked optimization candidates over a real historical window."""

    window: WindowResponse
    dataset: DatasetLiteral
    metric: MetricLiteral
    opportunities: list[OptimizationOpportunityResponse]
    assumptions: list[str]
    limitations: list[str]
    schedule_provenance: ScheduleProvenanceResponse
    meta: AnalyticsMetaResponse


class ScenarioRequest(OptimizationWindowRequestMixin):
    """Hypothetical service adjustment for one real CTA route.

    Exactly one of `frequency_multiplier` or `trip_delta` is required. A
    multiplier scales verified scheduled trips and service hours; a trip delta
    changes trips and scales hours by the resulting trip ratio.
    """

    route: str
    frequency_multiplier: float | None = Field(default=None, gt=0.0, le=100.0)
    trip_delta: int | None = Field(default=None, ge=-100000, le=100000)
    min_scheduled_trips: int | None = Field(default=None, ge=0)
    max_scheduled_trips: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_scenario(self) -> "ScenarioRequest":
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

        if (self.frequency_multiplier is None) == (self.trip_delta is None):
            raise ValueError(
                "supply exactly one of frequency_multiplier or trip_delta"
            )
        if (
            self.min_scheduled_trips is not None
            and self.max_scheduled_trips is not None
            and self.min_scheduled_trips > self.max_scheduled_trips
        ):
            raise ValueError("min_scheduled_trips must be on or before max_scheduled_trips")
        return self


class ScenarioMetricsResponse(OptimizationModel):
    """Scheduled service metrics used by a scenario."""

    scheduled_trips: float | None = Field(default=None, ge=0.0)
    scheduled_service_hours: float | None = Field(default=None, ge=0.0)
    observation_days: int = Field(ge=0)


class ScenarioChangeResponse(OptimizationModel):
    """Absolute and percentage differences for supported service metrics."""

    scheduled_trips_abs: float | None = None
    scheduled_trips_pct: float | None = None
    scheduled_service_hours_abs: float | None = None
    scheduled_service_hours_pct: float | None = None


class ScenarioResponse(OptimizationModel):
    """Hypothetical scenario comparison; never an operational result."""

    route: str
    window: WindowResponse
    dataset: DatasetLiteral
    metric: MetricLiteral
    status: ScenarioStatusLiteral
    baseline: ScenarioMetricsResponse
    proposed: ScenarioMetricsResponse
    change: ScenarioChangeResponse
    demand: RouteSummaryResponse | None
    service_comparison: DemandServiceComparisonResponse
    assumptions: list[str]
    limitations: list[str]
    unavailable_estimates: list[str]
    capacity_change: None = None
    schedule_provenance: ScheduleProvenanceResponse
    meta: AnalyticsMetaResponse
=======
"""Pydantic Schemas for Schedule Optimization Endpoints."""

from __future__ import annotations

from typing import Any, List, Optional
from app.schemas.common import BaseModel, Field


class OptimizationSimulateRequest(BaseModel):
    """Scenario simulation input."""
    route_id: str
    scenario_name: str = "Schedule Adjustment Scenario"
    frequency_multiplier: float = Field(default=1.0, ge=0.1, le=5.0)
    frequency_change_pct: Optional[float] = None
    target_headway_min: Optional[float] = Field(default=None, ge=1.0, le=240.0)
    stop_consolidation_pct: float = Field(default=0.0, ge=0.0, le=50.0)
    span_extension_hours: float = Field(default=0.0, ge=0.0, le=8.0)
    layover_ratio: float = Field(default=0.15, ge=0.05, le=0.5)

    def __init__(self, **data: Any) -> None:
        if "frequency_change_pct" in data and data["frequency_change_pct"] is not None:
            pct = float(data["frequency_change_pct"])
            data["frequency_multiplier"] = max(0.1, round(1.0 + pct / 100.0, 2))
        super().__init__(**data)


class OperationalMetricComparisonModel(BaseModel):
    """Comparison entry between baseline and simulated schedule."""
    metric_name: str
    baseline_value: float
    simulated_value: float
    absolute_change: float
    percentage_change: float
    unit: str


class OptimizationSimulateResponse(BaseModel):
    """Simulation results comparing before vs after schedule."""
    route_id: str
    route_short_name: str
    scenario_name: str
    baseline_trips: int
    simulated_trips: int
    baseline_headway_min: float
    simulated_headway_min: float
    baseline_trip_duration_min: float
    simulated_trip_duration_min: float
    baseline_vehicles_required: int
    simulated_vehicles_required: int
    baseline_vehicle_hours: float
    simulated_vehicle_hours: float
    baseline_vehicle_km: float
    simulated_vehicle_km: float
    baseline_speed_kmh: float
    simulated_speed_kmh: float
    comparisons: List[OperationalMetricComparisonModel] = []
    schedule_derived_notes: List[str] = []

    # Frontend compatibility fields
    route_name: str = ""
    current_trips: int = 0
    proposed_trips: int = 0
    current_avg_headway: Optional[float] = None
    proposed_avg_headway: Optional[float] = None
    trip_change_pct: float = 0.0
    headway_change_pct: Optional[float] = None
    is_hypothetical: bool = True
    notes: str = ""

    def __init__(self, **data: Any) -> None:
        if "route_short_name" in data and "route_name" not in data:
            data["route_name"] = str(data["route_short_name"])
        if "baseline_trips" in data and "current_trips" not in data:
            data["current_trips"] = int(data["baseline_trips"])
        if "simulated_trips" in data and "proposed_trips" not in data:
            data["proposed_trips"] = int(data["simulated_trips"])
        if "baseline_headway_min" in data and "current_avg_headway" not in data:
            data["current_avg_headway"] = float(data["baseline_headway_min"])
        if "simulated_headway_min" in data and "proposed_avg_headway" not in data:
            data["proposed_avg_headway"] = float(data["simulated_headway_min"])
        if "current_trips" in data and "proposed_trips" in data and "trip_change_pct" not in data:
            c = data["current_trips"]
            p = data["proposed_trips"]
            data["trip_change_pct"] = round(((p - c) / max(1, c)) * 100.0, 1)
        if "current_avg_headway" in data and "proposed_avg_headway" in data and "headway_change_pct" not in data:
            c = data.get("current_avg_headway")
            p = data.get("proposed_avg_headway")
            if c and p:
                data["headway_change_pct"] = round(((p - c) / max(0.1, c)) * 100.0, 1)
        if "schedule_derived_notes" in data and "notes" not in data:
            data["notes"] = " ".join(data.get("schedule_derived_notes", []))
        super().__init__(**data)
>>>>>>> origin/kishore
