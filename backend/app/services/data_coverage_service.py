"""Unified, read-only inventory of CTA datasets, artifacts, and coverage.

The service composes already verified analytics operations and performs only
file existence/size/hash reads on configured frozen paths. It never writes to
any source, never changes an artifact, and never exposes credentials.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.config import Settings
from ..schemas.data_coverage import (
    ArtifactEntryResponse,
    DataCoverageResponse,
    DatasetCoverageEntryResponse,
    DatasetStatusLiteral,
    RouteCatalogResponse,
)
from .analytics_common import (
    DATASET_SOURCES,
    AnalyticsConfigurationError,
    AnalyticsDataError,
    AnalyticsDataset,
)
from .analytics_service import AnalyticsService
from .coverage import FrozenCoverage
from .model_evaluation import EXPECTED_TRAINING_REPORT_SHA256
from .model_loading import (
    EXPECTED_BUNDLE_SHA256,
    EXPECTED_CONTRACT_SHA256,
    EXPECTED_MODEL_SHA256,
)
from .routes import KnownRouteCatalog

HASH_CHUNK_BYTES = 1024 * 1024

EXPECTED_ARTIFACT_HASHES: dict[str, str] = {
    "frozen_history": "d61fd1b1c99571140a66f3ff98cf78968a489127ee122191c7433cf75321d09d",
    "preprocessing_manifest": "e0fdb71f96563b03f4543c69387cab8645d9767f2aef7cf8ed3f9fad44ad1e0f",
    "p2_features": "7a40b8034eb34105c7bcf53397d8e9025cac98c7f6dc3a17f2c5bffc8964182d",
    "selected_model": EXPECTED_MODEL_SHA256,
    "serving_bundle": EXPECTED_BUNDLE_SHA256,
    "feature_contract": EXPECTED_CONTRACT_SHA256,
    "training_report": EXPECTED_TRAINING_REPORT_SHA256,
}

DATA_COVERAGE_LIMITATIONS: tuple[str, ...] = (
    "All ridership datasets are CTA daily observations; no hourly ridership is available.",
    "Frozen evidence ends on 2026-07-31 and is not extended by live telemetry.",
    "Provisional observations after the frozen window are reported separately.",
    "Missing route-days are counted, never imputed, interpolated, or zero-filled.",
    "Bus Tracker vehicle and prediction data are live CTA telemetry, not passenger counts.",
    "Credential values are never returned; only presence flags are reported.",
)


def _path_text(path: Path | None) -> str:
    return str(path) if path is not None else "not_configured"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


class DataCoverageService:
    """Build a truthful inventory from configured paths and analytics results."""

    def __init__(self, settings: Settings, analytics: AnalyticsService) -> None:
        self._settings = settings
        self._analytics = analytics

    def _artifact(
        self,
        role: str,
        filename: str | None,
        root: Path | None,
        *,
        expected_key: str | None = None,
        hash_large_file: bool = False,
    ) -> ArtifactEntryResponse:
        path = root / filename if root is not None and filename else None
        expected = EXPECTED_ARTIFACT_HASHES.get(expected_key or "")
        if path is None or not path.is_file():
            return ArtifactEntryResponse(
                role=role,
                filename=filename or "not_configured",
                path=_path_text(path),
                present=False,
                expected_sha256=expected,
                actual_sha256=None,
                hash_matches=None,
            )
        size = path.stat().st_size
        should_hash = expected is not None or hash_large_file
        actual = _sha256(path) if should_hash else None
        return ArtifactEntryResponse(
            role=role,
            filename=filename or path.name,
            path=str(path),
            present=True,
            size_bytes=size,
            expected_sha256=expected,
            actual_sha256=actual,
            hash_matches=(actual == expected) if expected and actual else None,
        )

    def _artifacts(self) -> list[ArtifactEntryResponse]:
        settings = self._settings
        return [
            self._artifact(
                "frozen_history",
                settings.history_file,
                settings.history_root,
                expected_key="frozen_history",
            ),
            self._artifact(
                "preprocessing_manifest",
                settings.preprocessing_manifest,
                settings.cta_processed_dir,
                expected_key="preprocessing_manifest",
            ),
            self._artifact(
                "p2_features",
                settings.p2_features_file,
                settings.cta_processed_dir,
                expected_key="p2_features",
            ),
            self._artifact(
                "eligibility_detail",
                settings.eligibility_detail_file,
                settings.cta_processed_dir,
            ),
            self._artifact(
                "selected_model",
                settings.model_file,
                settings.artifact_root,
                expected_key="selected_model",
                hash_large_file=True,
            ),
            self._artifact(
                "serving_bundle",
                settings.serving_bundle,
                settings.artifact_root,
                expected_key="serving_bundle",
            ),
            self._artifact(
                "feature_contract",
                settings.feature_contract,
                settings.artifact_root,
                expected_key="feature_contract",
            ),
            self._artifact(
                "validation_report",
                settings.validation_report,
                settings.artifact_root,
            ),
            self._artifact(
                "training_report",
                settings.training_report,
                settings.artifact_root,
                expected_key="training_report",
            ),
            self._artifact(
                "validation_predictions",
                settings.validation_predictions,
                settings.artifact_root,
            ),
            self._artifact(
                "test_predictions",
                settings.test_predictions,
                settings.artifact_root,
            ),
        ]

    def _dataset(
        self,
        dataset: AnalyticsDataset,
        *,
        path: Path | None,
        frozen: bool,
        expected_routes_source: str,
        sample_limit: int,
    ) -> DatasetCoverageEntryResponse:
        status: DatasetStatusLiteral = "available"
        reason: str | None = None
        coverage_start = None
        coverage_end = None
        observed_route_days: int | None = None
        route_count: int | None = None
        source_hash: str | None = None
        quality: Any = None
        try:
            report = self._analytics.quality_report(
                dataset=dataset,
                start_date=None,
                end_date=None,
                expected_routes_source=expected_routes_source,  # type: ignore[arg-type]
                sample_limit=sample_limit,
            )
        except (AnalyticsConfigurationError, AnalyticsDataError, ValueError) as exc:
            status = "unavailable"
            reason = str(exc)
        else:
            coverage_start = report.meta.coverage_start
            coverage_end = report.meta.coverage_end
            observed_route_days = report.summary.observed_route_days
            route_count = report.meta.route_count
            source_hash = report.source_hash
            quality = report.summary
        final_reason = reason
        if status == "available" and path is not None and not path.is_file():
            status = "unavailable"
            final_reason = "configured source file is not present"
        return DatasetCoverageEntryResponse(
            dataset=dataset.value,
            source=DATASET_SOURCES[dataset.value],
            path=_path_text(path),
            status=status,
            frozen=frozen,
            coverage_start=coverage_start,
            coverage_end=coverage_end,
            observed_route_days=observed_route_days,
            route_count=route_count,
            source_hash=source_hash,
            quality=quality,
            reason=final_reason,
        )

    def _route_catalog(self) -> RouteCatalogResponse:
        try:
            catalog = KnownRouteCatalog.from_settings(self._settings)
        except (OSError, TypeError, ValueError) as exc:
            return RouteCatalogResponse(
                status="unavailable",
                source="p2_features:train_split",
                known_route_count=None,
                known_routes_sample=[],
                reason=str(exc),
            )
        return RouteCatalogResponse(
            status="available",
            source="p2_features:train_split",
            known_route_count=len(catalog.routes),
            known_routes_sample=sorted(catalog.routes)[:20],
            reason=None,
        )

    def report(self) -> DataCoverageResponse:
        settings = self._settings
        diagnostics: list[str] = []
        try:
            frozen_window = FrozenCoverage.from_settings(settings)
        except (KeyError, OSError, TypeError, ValueError) as exc:
            frozen_window = None
            diagnostics.append(f"frozen window unavailable: {exc}")

        sample_limit = min(20, max(1, settings.analytics_sample_limit))
        raw_path = (
            settings.history_root / settings.history_file
            if settings.history_root is not None and settings.history_file
            else None
        )
        p2_path = (
            settings.cta_processed_dir / settings.p2_features_file
            if settings.cta_processed_dir is not None and settings.p2_features_file
            else None
        )
        datasets = [
            self._dataset(
                AnalyticsDataset.FROZEN_RAW,
                path=raw_path,
                frozen=True,
                expected_routes_source="known_catalog",
                sample_limit=sample_limit,
            ),
            self._dataset(
                AnalyticsDataset.P2_FEATURES,
                path=p2_path,
                frozen=True,
                expected_routes_source="known_catalog",
                sample_limit=sample_limit,
            ),
            self._dataset(
                AnalyticsDataset.PROVISIONAL_RAW,
                path=raw_path,
                frozen=False,
                expected_routes_source="observed",
                sample_limit=sample_limit,
            ),
        ]
        artifacts = self._artifacts()
        for artifact in artifacts:
            if not artifact.present:
                diagnostics.append(f"{artifact.role} artifact is not present")
            elif artifact.hash_matches is False:
                diagnostics.append(f"{artifact.role} artifact hash does not match the frozen baseline")
        route_catalog = self._route_catalog()
        if route_catalog.status == "unavailable":
            diagnostics.append("known-route catalog is unavailable")

        return DataCoverageResponse(
            generated_at=datetime.now(timezone.utc),
            frozen_window=(
                None
                if frozen_window is None
                else {"start": frozen_window.start, "end": frozen_window.end}
            ),
            datasets=datasets,
            artifacts=artifacts,
            route_catalog=route_catalog,
            sources={
                "cta_daily_ridership": settings.socrata_resource_url,
                "cta_daily_ridership_dataset_id": settings.socrata_dataset_id,
                "cta_bus_tracker": settings.cta_tracker_base_url,
                "frozen_modelling_workspace": _path_text(settings.springboard_root),
                "operational_ridership_cache": str(settings.ridership_cache_path),
                "cta_bus_tracker_credential": (
                    "configured" if settings.cta_bus_tracker_api_key else "not_configured"
                ),
            },
            limitations=list(DATA_COVERAGE_LIMITATIONS),
            diagnostics=diagnostics,
        )
