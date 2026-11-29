"""Strict schemas for backend architecture, pipeline, and diagnostics."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

StageStatusLiteral = Literal["available", "configured", "unavailable", "warning"]
DependencyStatusLiteral = Literal["configured", "missing", "not_applicable"]
CheckStatusLiteral = Literal["ok", "warning", "unavailable"]


class SystemModel(BaseModel):
    """Common strict model configuration for system diagnostics."""

    model_config = ConfigDict(extra="forbid")


class ApiArchitectureResponse(SystemModel):
    """Observable API structure without credentials or internal secrets."""

    service: str
    version: str
    active_api_prefix: str
    configured_api_prefix: str
    api_prefix_override_ignored: bool
    root_health_aliases: list[str]
    docs_paths: list[str]
    cors_origins: list[str]
    allowed_methods: list[str]
    authentication: Literal["none"]
    canonical_prefix_note: str


class PipelineStageResponse(SystemModel):
    """One documented processing or serving stage."""

    stage: str
    description: str
    inputs: list[str]
    outputs: list[str]
    status: StageStatusLiteral
    detail: str | None


class DependencyResponse(SystemModel):
    """One configuration or file dependency; values never include secrets."""

    name: str
    kind: Literal["configuration", "dataset", "artifact", "credential", "service"]
    value: str
    status: DependencyStatusLiteral
    detail: str | None


class DiagnosticCheckResponse(SystemModel):
    """One non-secret operational diagnostic."""

    name: str
    status: CheckStatusLiteral
    detail: str


class ModelContractSummaryResponse(SystemModel):
    """Frozen model contract summary for pipeline consumers."""

    selected_model: str
    feature_count: int = Field(ge=0)
    feature_names: list[str]
    forecast_horizon: Literal[1]
    frozen_evidence_end: date | None
    live_telemetry_used_as_model_input: bool


class SystemPipelineResponse(SystemModel):
    """Backend architecture and pipeline-health view for the dashboard."""

    generated_at: datetime
    architecture: ApiArchitectureResponse
    stages: list[PipelineStageResponse]
    dependencies: list[DependencyResponse]
    lineage: list[str]
    model_contract: ModelContractSummaryResponse
    checks: list[DiagnosticCheckResponse]
    limitations: list[str]
    diagnostics: list[str]
