"""Strict schemas for the unified CTA dataset and artifact coverage view."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .analytics import DatasetLiteral, QualitySummaryResponse, WindowResponse

DatasetStatusLiteral = Literal["available", "unavailable"]


class CoverageModel(BaseModel):
    """Common strict model configuration for coverage responses."""

    model_config = ConfigDict(extra="forbid")


class DatasetCoverageEntryResponse(CoverageModel):
    """Coverage and quality facts for one approved ridership dataset scope."""

    dataset: DatasetLiteral
    source: str
    path: str
    status: DatasetStatusLiteral
    frozen: bool
    coverage_start: date | None
    coverage_end: date | None
    observed_route_days: int | None = Field(default=None, ge=0)
    route_count: int | None = Field(default=None, ge=0)
    source_hash: str | None = Field(default=None, min_length=64, max_length=64)
    quality: QualitySummaryResponse | None
    reason: str | None


class ArtifactEntryResponse(CoverageModel):
    """Presence and hash verification of one frozen artifact."""

    role: str
    filename: str
    path: str
    present: bool
    size_bytes: int | None = Field(default=None, ge=0)
    expected_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    actual_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    hash_matches: bool | None


class RouteCatalogResponse(CoverageModel):
    """Known-route catalog provenance from frozen P2 training rows."""

    status: DatasetStatusLiteral
    source: str
    known_route_count: int | None = Field(default=None, ge=0)
    known_routes_sample: list[str]
    reason: str | None


class DataCoverageResponse(CoverageModel):
    """Frozen and provisional data inventory with provenance and quality."""

    generated_at: datetime
    frozen_window: WindowResponse | None
    datasets: list[DatasetCoverageEntryResponse]
    artifacts: list[ArtifactEntryResponse]
    route_catalog: RouteCatalogResponse
    sources: dict[str, str]
    limitations: list[str]
    diagnostics: list[str]
