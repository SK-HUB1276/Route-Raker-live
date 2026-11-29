"""Strict response schemas for evidence-only exploratory ridership analysis.

Every value in these models is derived from observed CTA daily ridership data
already exposed by the historical analytics service. No value is imputed,
simulated, or inferred from live vehicle telemetry.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .analytics import (
    AnalyticsMetaResponse,
    DatasetLiteral,
    DayOfWeekBucketResponse,
    SeriesGranularityLiteral,
    TemporalPointResponse,
    WindowResponse,
)


class EdaModel(BaseModel):
    """Common strict model configuration for EDA responses."""

    model_config = ConfigDict(extra="forbid")


class DescriptiveStatResponse(EdaModel):
    """Descriptive statistics computed from observed values only."""

    field: str
    count: int = Field(ge=0)
    min: float | None = None
    max: float | None = None
    mean: float | None = None
    median: float | None = None
    std_dev: float | None = None
    p25: float | None = None
    p75: float | None = None
    total: float | None = None


class DistributionBinResponse(EdaModel):
    """One equal-width bin of a route-level observed distribution."""

    bin_start: float = Field(ge=0.0)
    bin_end: float = Field(ge=0.0)
    route_count: int = Field(ge=0)


class RoutePatternResponse(EdaModel):
    """Observed daily-ridership pattern for one route in the selected window."""

    route: str
    observed_days: int = Field(ge=0)
    coverage_fraction: float = Field(ge=0.0, le=1.0)
    total_rides: int = Field(ge=0)
    avg_daily_rides: float = Field(ge=0.0)
    min_daily_rides: float | None = Field(default=None, ge=0.0)
    max_daily_rides: float | None = Field(default=None, ge=0.0)
    std_dev_daily_rides: float | None = Field(default=None, ge=0.0)
    first_date: date | None
    last_date: date | None


class EdaFindingResponse(EdaModel):
    """A transparent finding with a machine-readable code."""

    code: str
    severity: Literal["info", "warning"]
    message: str
    value: float | int | str | None = None


class EdaSummaryResponse(EdaModel):
    """Descriptive EDA over real historical CTA ridership."""

    generated_at: datetime
    meta: AnalyticsMetaResponse
    window: WindowResponse
    dataset: DatasetLiteral
    route_count: int = Field(ge=0)
    observation_count: int = Field(ge=0)
    descriptive_statistics: list[DescriptiveStatResponse]
    distribution: list[DistributionBinResponse]
    route_patterns: list[RoutePatternResponse]
    findings: list[EdaFindingResponse]
    methodology: list[str]
    limitations: list[str]


class EdaTrendsResponse(EdaModel):
    """Calendar trends and day-of-week seasonality from observed data."""

    meta: AnalyticsMetaResponse
    granularity: SeriesGranularityLiteral
    series: list[TemporalPointResponse]
    day_of_week: list[DayOfWeekBucketResponse]
    methodology: list[str]
    limitations: list[str]


class EdaAnomalyResponse(EdaModel):
    """One observed daily value outside a documented IQR rule."""

    route: str
    date: date
    value: float = Field(ge=0.0)
    direction: Literal["low", "high"]
    method: str
    lower_bound: float
    upper_bound: float
    reason: str


class EdaAnomaliesResponse(EdaModel):
    """IQR-based anomaly candidates; no observation is altered."""

    meta: AnalyticsMetaResponse
    method: str
    iqr_multiplier: float = Field(gt=0.0)
    routes_examined: int = Field(ge=0)
    points_examined: int = Field(ge=0)
    anomalies: list[EdaAnomalyResponse]
    methodology: list[str]
    limitations: list[str]


class EdaCorrelationResponse(EdaModel):
    """Pairwise Pearson correlation only when enough aligned days exist."""

    route_a: str
    route_b: str
    pearson_r: float | None
    aligned_days: int = Field(ge=0)
    status: Literal["computed", "insufficient_samples", "zero_variance"]
    reason: str | None


class EdaCorrelationsResponse(EdaModel):
    """Route-pair correlations computed from aligned observed daily rides."""

    meta: AnalyticsMetaResponse
    correlations: list[EdaCorrelationResponse]
    routes_examined: int = Field(ge=0)
    min_observations: int = Field(ge=1)
    methodology: list[str]
    limitations: list[str]
