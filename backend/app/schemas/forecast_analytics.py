"""Strict schemas for Phase 7 forecasting analytics and provenance APIs.

These contracts expose only frozen one-day-ahead evidence. Scenario integration
keeps predictions in a dedicated field so they are never interpreted as observed
ridership.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..services.history import normalize_route
from .forecast import ForecastResponse
from .optimization import ScenarioRequest, ScenarioResponse

SplitLiteral = Literal["validation", "test"]
HorizonLiteral = Literal[1]
ModelIdLiteral = Literal["p2_rf_demand"]
PolicyLiteral = Literal["p2"]
FamilyLiteral = Literal["rf_demand"]


class ForecastAnalyticsModel(BaseModel):
    """Common strict model for Phase 7 request and response payloads."""

    model_config = ConfigDict(extra="forbid")


class WindowResponse(ForecastAnalyticsModel):
    start: date
    end: date


class SplitRangeSetResponse(ForecastAnalyticsModel):
    train: WindowResponse
    validation: WindowResponse
    test: WindowResponse


class SplitRangesResponse(ForecastAnalyticsModel):
    matched: SplitRangeSetResponse
    demand_full: SplitRangeSetResponse


class SelectionBasisResponse(ForecastAnalyticsModel):
    population: str
    rule: str
    test_used_for_selection: Literal[False]
    policy_selected_from_specification: Literal[True]


class SourceFingerprintResponse(ForecastAnalyticsModel):
    actual_sha256: str
    specification_sha256: str
    matches_specification: bool
    mismatch_documented: bool


class ArtifactProvenanceResponse(ForecastAnalyticsModel):
    filename: str
    sha256: str = Field(min_length=64, max_length=64)
    rows: int | None = Field(default=None, ge=0)
    verified: Literal[True]


class ModelProvenanceResponse(ForecastAnalyticsModel):
    selected_model: ModelIdLiteral
    selected_policy: Literal["P2"]
    contract_version: Literal["cta_v38_ml_v1"]
    feature_names: list[str]
    model_sha256: str = Field(min_length=64, max_length=64)
    bundle_sha256: str = Field(min_length=64, max_length=64)
    contract_sha256: str = Field(min_length=64, max_length=64)
    serving_window: WindowResponse
    split_ranges: SplitRangesResponse
    selection_basis: SelectionBasisResponse
    source_fingerprint: SourceFingerprintResponse
    evaluation_report_sha256: str = Field(min_length=64, max_length=64)
    artifacts: list[ArtifactProvenanceResponse]
    limitations: list[str]


class ForecastRequestProvenanceResponse(ForecastAnalyticsModel):
    model_id: ModelIdLiteral
    model_sha256: str = Field(min_length=64, max_length=64)
    bundle_sha256: str = Field(min_length=64, max_length=64)
    contract_sha256: str = Field(min_length=64, max_length=64)
    feature_names: list[str]
    serving_window: WindowResponse
    limitations: list[str]


class ForecastSupportResponse(ForecastAnalyticsModel):
    target_date: date
    horizon: HorizonLiteral
    model_id: ModelIdLiteral
    supported: bool
    reason: str | None
    serving_window: WindowResponse
    provenance: ForecastRequestProvenanceResponse


class RouteForecastRequest(ForecastAnalyticsModel):
    """Batch one-day-ahead forecast request for up to 50 frozen routes."""

    routes: list[str] = Field(min_length=1, max_length=50)
    target_date: date
    horizon: HorizonLiteral = 1

    @field_validator("routes")
    @classmethod
    def normalize_routes(cls, values: list[str]) -> list[str]:
        normalized = [normalize_route(value) for value in values]
        if len(set(normalized)) != len(normalized):
            raise ValueError("routes must be unique after normalization")
        return normalized


class ForecastCoverageSummaryResponse(ForecastAnalyticsModel):
    requested_routes: int = Field(ge=0)
    successful_routes: int = Field(ge=0)
    withheld_routes: int = Field(ge=0)
    unavailable_routes: list[str]


class BatchForecastResponse(ForecastAnalyticsModel):
    target_date: date
    horizon: HorizonLiteral
    model_id: ModelIdLiteral
    results: list[ForecastResponse]
    coverage: ForecastCoverageSummaryResponse
    provenance: ForecastRequestProvenanceResponse


class MetricFieldsResponse(ForecastAnalyticsModel):
    target_rows: int = Field(ge=0)
    scored_rows: int = Field(ge=0)
    withheld_rows: int = Field(ge=0)
    withheld_fraction: float = Field(ge=0.0, le=1.0)
    abs_error_sum: float = Field(ge=0.0)
    actual_sum: float = Field(ge=0.0)
    mae: float | None = Field(default=None, ge=0.0)
    rmse: float | None = Field(default=None, ge=0.0)
    wape_percent: float | None = Field(default=None, ge=0.0)
    wape_valid: bool
    wape_invalid_reason: str | None
    withheld_reasons: str


class OverallMetricsResponse(MetricFieldsResponse):
    split: SplitLiteral
    model_id: ModelIdLiteral
    policy: PolicyLiteral
    family: FamilyLiteral
    provenance: ModelProvenanceResponse


class RouteMetricsResponse(MetricFieldsResponse):
    route: str
    split: SplitLiteral
    model_id: ModelIdLiteral
    availability: Literal["scored", "no_scored_rows"]
    provenance: ModelProvenanceResponse


class RouteCoverageEntryResponse(ForecastAnalyticsModel):
    route: str
    target_rows: int = Field(ge=0)
    scored_rows: int = Field(ge=0)
    withheld_rows: int = Field(ge=0)
    withheld_fraction: float = Field(ge=0.0, le=1.0)
    withheld_reasons: str
    availability: Literal["complete", "partial", "unavailable"]


class PredictionCoverageResponse(ForecastAnalyticsModel):
    split: SplitLiteral
    model_id: ModelIdLiteral
    target_routes: int = Field(ge=0)
    complete_routes: int = Field(ge=0)
    partial_routes: int = Field(ge=0)
    unavailable_routes: int = Field(ge=0)
    routes: list[RouteCoverageEntryResponse]
    provenance: ModelProvenanceResponse


class ActualPredictedRowResponse(ForecastAnalyticsModel):
    date: date
    actual_rides: float = Field(ge=0.0)
    predicted_demand: float | None = Field(default=None, ge=0.0)
    eligible: bool
    withhold_reason: str | None


class ActualPredictedResponse(ForecastAnalyticsModel):
    split: SplitLiteral
    route: str
    window: WindowResponse
    rows: list[ActualPredictedRowResponse]
    row_count: int = Field(ge=0)
    total_matching_rows: int = Field(ge=0)
    truncated: bool
    provenance: ModelProvenanceResponse


class ScenarioWithForecastRequest(ScenarioRequest):
    """A hypothetical scenario plus an explicitly separate forecast request."""

    forecast_date: date
    horizon: HorizonLiteral = 1


class ScenarioWithForecastResponse(ForecastAnalyticsModel):
    scenario: ScenarioResponse
    forecast: ForecastResponse
    prediction_role: Literal["forecast_prediction_not_observed_ridership"]
    interpretation: list[str]


ForecastAnalyticsErrorDetail = Annotated[str, Field(description="Structured error message.")]
