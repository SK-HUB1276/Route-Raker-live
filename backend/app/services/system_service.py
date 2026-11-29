"""Non-secret architecture and pipeline diagnostics for the RouteRanker API.

This service reports configuration, file availability, and lineage from the
settings object and frozen artifacts. It does not start jobs, call upstreams,
load a model, or expose credential values.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from ..core.config import DEFAULT_API_PREFIX, Settings
from ..schemas.system import (
    ApiArchitectureResponse,
    DependencyResponse,
    DiagnosticCheckResponse,
    ModelContractSummaryResponse,
    PipelineStageResponse,
    SystemPipelineResponse,
)
from .coverage import FrozenCoverage
from .data_coverage_service import EXPECTED_ARTIFACT_HASHES, _sha256
from .forecast import FORECAST_HORIZON
from .model_loading import EXPECTED_FEATURES

ACTIVE_API_PREFIX = "/api/v1"

SYSTEM_LIMITATIONS: tuple[str, ...] = (
    "Health and readiness are foundation-only; they do not verify CTA upstreams or frozen artifacts.",
    "This view reports configuration and file evidence; it is not a job-run history or orchestration status.",
    "Replay sessions are process-local and do not survive a backend restart.",
    "The API has no authentication layer; credentials remain server-side and are not returned.",
    "Validation errors may use either a string or a structured array in the detail field.",
    "Bus Tracker telemetry is never used as model input, ridership, or an operational recommendation.",
)


def _path_text(path: Path | None) -> str:
    return str(path) if path is not None else "not_configured"


class SystemPipelineService:
    """Describe the implemented pipeline and its current configuration."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _file_dependency(
        self,
        name: str,
        path: Path | None,
        *,
        kind: str = "artifact",
    ) -> DependencyResponse:
        present = path is not None and path.is_file()
        return DependencyResponse(
            name=name,
            kind=kind,  # type: ignore[arg-type]
            value=_path_text(path),
            status="configured" if present else "missing",
            detail=("read-only file is present" if present else "configured file is not present"),
        )

    def _dependencies(self) -> list[DependencyResponse]:
        settings = self._settings
        artifacts = [
            self._file_dependency(
                "preprocessing_manifest",
                settings.cta_processed_dir / settings.preprocessing_manifest
                if settings.cta_processed_dir and settings.preprocessing_manifest
                else None,
            ),
            self._file_dependency(
                "p2_features",
                settings.cta_processed_dir / settings.p2_features_file
                if settings.cta_processed_dir and settings.p2_features_file
                else None,
                kind="dataset",
            ),
            self._file_dependency(
                "frozen_history",
                settings.history_root / settings.history_file
                if settings.history_root and settings.history_file
                else None,
                kind="dataset",
            ),
            self._file_dependency(
                "selected_model",
                settings.artifact_root / settings.model_file
                if settings.artifact_root and settings.model_file
                else None,
            ),
            self._file_dependency(
                "serving_bundle",
                settings.artifact_root / settings.serving_bundle
                if settings.artifact_root and settings.serving_bundle
                else None,
            ),
            self._file_dependency(
                "feature_contract",
                settings.artifact_root / settings.feature_contract
                if settings.artifact_root and settings.feature_contract
                else None,
            ),
            self._file_dependency(
                "training_report",
                settings.artifact_root / settings.training_report
                if settings.artifact_root and settings.training_report
                else None,
            ),
            self._file_dependency(
                "validation_predictions",
                settings.artifact_root / settings.validation_predictions
                if settings.artifact_root and settings.validation_predictions
                else None,
            ),
            self._file_dependency(
                "test_predictions",
                settings.artifact_root / settings.test_predictions
                if settings.artifact_root and settings.test_predictions
                else None,
            ),
        ]
        return [
            DependencyResponse(
                name="springboard_root",
                kind="configuration",
                value=_path_text(settings.springboard_root),
                status="configured"
                if settings.springboard_root is not None and settings.springboard_root.is_dir()
                else "missing",
                detail="read-only frozen modelling workspace",
            ),
            DependencyResponse(
                name="artifact_root",
                kind="configuration",
                value=_path_text(settings.artifact_root),
                status="configured"
                if settings.artifact_root is not None and settings.artifact_root.is_dir()
                else "missing",
                detail="frozen model and evaluation artifact directory",
            ),
            DependencyResponse(
                name="cta_processed_dir",
                kind="configuration",
                value=_path_text(settings.cta_processed_dir),
                status="configured"
                if settings.cta_processed_dir is not None and settings.cta_processed_dir.is_dir()
                else "missing",
                detail="frozen preprocessing output directory",
            ),
            DependencyResponse(
                name="cta_daily_ridership_source",
                kind="service",
                value=settings.socrata_resource_url,
                status="configured" if settings.socrata_resource_url else "missing",
                detail=f"CTA Socrata dataset {settings.socrata_dataset_id}",
            ),
            DependencyResponse(
                name="cta_bus_tracker",
                kind="service",
                value=settings.cta_tracker_base_url,
                status="configured" if settings.cta_tracker_base_url else "missing",
                detail="server-side CTA Bus Tracker v3 connector",
            ),
            DependencyResponse(
                name="cta_bus_tracker_credential",
                kind="credential",
                value="server_side_environment",
                status="configured" if settings.cta_bus_tracker_api_key else "missing",
                detail="presence only; the credential value is never returned",
            ),
            DependencyResponse(
                name="operational_history_root",
                kind="configuration",
                value=_path_text(settings.operational_history_root),
                status="not_applicable"
                if settings.operational_history_root is None
                else (
                    "configured"
                    if settings.operational_history_root.is_dir()
                    else "missing"
                ),
                detail="optional operational history; frozen evidence is not extended by it",
            ),
            *artifacts,
        ]

    def _stages(self, dependencies: list[DependencyResponse]) -> list[PipelineStageResponse]:
        by_name = {item.name: item for item in dependencies}

        def stage_status(names: list[str], *, service_names: list[str] | None = None) -> tuple[str, str]:
            missing = [name for name in names if by_name[name].status != "configured"]
            service_missing = [
                name
                for name in (service_names or [])
                if by_name[name].status != "configured"
            ]
            if not missing and not service_missing:
                return "available", "all declared dependencies are present"
            if service_missing and not missing:
                return "warning", f"service dependencies need attention: {', '.join(service_missing)}"
            return "unavailable", f"missing dependencies: {', '.join(missing)}"

        source_status, source_detail = stage_status(
            [],
            service_names=["cta_daily_ridership_source", "cta_bus_tracker"],
        )
        preprocess_status, preprocess_detail = stage_status(
            ["preprocessing_manifest", "p2_features", "frozen_history"]
        )
        analytics_status, analytics_detail = stage_status(
            ["frozen_history", "p2_features", "preprocessing_manifest"]
        )
        model_status, model_detail = stage_status(
            ["selected_model", "serving_bundle", "feature_contract"]
        )
        evidence_status, evidence_detail = stage_status(
            ["training_report", "validation_predictions", "test_predictions"]
        )

        return [
            PipelineStageResponse(
                stage="source_ingestion",
                description="CTA daily bus ridership and Bus Tracker v3 are fetched server-side.",
                inputs=["CTA Socrata daily ridership", "CTA Bus Tracker v3"],
                outputs=["operational ridership cache", "normalized vehicle/prediction snapshots"],
                status=source_status,
                detail=source_detail,
            ),
            PipelineStageResponse(
                stage="frozen_preprocessing",
                description="Frozen CTA inputs are transformed into P2 forecasting features.",
                inputs=["cta_ridership.csv", "preprocessing_manifest.json"],
                outputs=["daily_forecasting_features_p2.csv", "frozen target window"],
                status=preprocess_status,
                detail=preprocess_detail,
            ),
            PipelineStageResponse(
                stage="historical_analytics",
                description="Observed daily ridership is aggregated without imputation.",
                inputs=["frozen_raw", "p2_features", "provisional_raw"],
                outputs=["analytics, replay, productivity, and EDA API responses"],
                status=analytics_status,
                detail=analytics_detail,
            ),
            PipelineStageResponse(
                stage="model_serving",
                description="The frozen p2_rf_demand model serves horizon-1 forecasts only.",
                inputs=["p2_rf_demand.joblib", "serving_bundle.joblib", "feature_contract.json"],
                outputs=["forecast API responses with withholdings preserved"],
                status=model_status,
                detail=model_detail,
            ),
            PipelineStageResponse(
                stage="frozen_evaluation",
                description="Hash-verified frozen metrics and predictions back model analytics.",
                inputs=["training_evaluation_report.json", "validation_predictions.csv", "test_predictions.csv"],
                outputs=["model performance and coverage API responses"],
                status=evidence_status,
                detail=evidence_detail,
            ),
            PipelineStageResponse(
                stage="api_delivery",
                description="FastAPI exposes canonical /api/v1 routes with server-side credentials.",
                inputs=["verified services", "environment configuration"],
                outputs=["JSON API responses", "OpenAPI schema"],
                status="available",
                detail="application routes are registered",
            ),
        ]

    def _checks(self, dependencies: list[DependencyResponse]) -> list[DiagnosticCheckResponse]:
        checks: list[DiagnosticCheckResponse] = []
        foundation = self._settings.validate_foundation()
        for name, passed in foundation.items():
            checks.append(
                DiagnosticCheckResponse(
                    name=f"foundation.{name}",
                    status="ok" if passed else "warning",
                    detail="passed" if passed else "foundation invariant failed",
                )
            )
        for dependency in dependencies:
            if dependency.kind == "credential":
                checks.append(
                    DiagnosticCheckResponse(
                        name="credential.cta_bus_tracker_api_key",
                        status="ok" if dependency.status == "configured" else "warning",
                        detail="credential is configured server-side"
                        if dependency.status == "configured"
                        else "live CTA feeds will return a structured configuration error",
                    )
                )
            elif dependency.kind in {"artifact", "dataset", "configuration"}:
                if dependency.status == "not_applicable":
                    continue
                checks.append(
                    DiagnosticCheckResponse(
                        name=f"dependency.{dependency.name}",
                        status="ok" if dependency.status == "configured" else "unavailable",
                        detail=dependency.detail or dependency.status,
                    )
                )
        for role, expected_hash in EXPECTED_ARTIFACT_HASHES.items():
            path: Path | None = None
            if role == "frozen_history" and self._settings.history_root and self._settings.history_file:
                path = self._settings.history_root / self._settings.history_file
            elif (
                role == "preprocessing_manifest"
                and self._settings.cta_processed_dir
                and self._settings.preprocessing_manifest
            ):
                path = self._settings.cta_processed_dir / self._settings.preprocessing_manifest
            elif (
                role == "p2_features"
                and self._settings.cta_processed_dir
                and self._settings.p2_features_file
            ):
                path = self._settings.cta_processed_dir / self._settings.p2_features_file
            elif self._settings.artifact_root:
                filename = {
                    "selected_model": self._settings.model_file,
                    "serving_bundle": self._settings.serving_bundle,
                    "feature_contract": self._settings.feature_contract,
                    "training_report": self._settings.training_report,
                }.get(role)
                if filename:
                    path = self._settings.artifact_root / filename
            if path is None:
                continue
            if not path.is_file():
                checks.append(
                    DiagnosticCheckResponse(
                        name=f"hash.{role}",
                        status="unavailable",
                        detail="configured artifact is not present",
                    )
                )
                continue
            try:
                actual = _sha256(path)
            except OSError:
                checks.append(
                    DiagnosticCheckResponse(
                        name=f"hash.{role}",
                        status="unavailable",
                        detail="artifact could not be read for hash verification",
                    )
                )
                continue
            checks.append(
                DiagnosticCheckResponse(
                    name=f"hash.{role}",
                    status="ok" if actual == expected_hash else "warning",
                    detail="matches frozen baseline" if actual == expected_hash else "hash differs from frozen baseline",
                )
            )
        if self._settings.api_prefix != ACTIVE_API_PREFIX:
            checks.append(
                DiagnosticCheckResponse(
                    name="configuration.api_prefix",
                    status="warning",
                    detail=(
                        f"{self._settings.api_prefix} is configured but routing is hardcoded to "
                        f"{ACTIVE_API_PREFIX}"
                    ),
                )
            )
        return checks

    def report(self) -> SystemPipelineResponse:
        dependencies = self._dependencies()
        stages = self._stages(dependencies)
        checks = self._checks(dependencies)
        try:
            frozen_end = FrozenCoverage.from_settings(self._settings).end
        except (KeyError, OSError, TypeError, ValueError):
            frozen_end = None
            checks.append(
                DiagnosticCheckResponse(
                    name="contract.frozen_evidence_end",
                    status="unavailable",
                    detail="preprocessing manifest could not be read; frozen evidence end is unavailable",
                )
            )

        architecture = ApiArchitectureResponse(
            service=self._settings.service_name,
            version=self._settings.version,
            active_api_prefix=ACTIVE_API_PREFIX,
            configured_api_prefix=self._settings.api_prefix,
            api_prefix_override_ignored=self._settings.api_prefix != ACTIVE_API_PREFIX,
            root_health_aliases=["/health", "/health/ready"],
            docs_paths=["/docs", "/redoc", "/openapi.json"],
            cors_origins=list(self._settings.cors_origins),
            allowed_methods=["GET", "POST", "OPTIONS"],
            authentication="none",
            canonical_prefix_note=(
                f"Canonical routes start with {ACTIVE_API_PREFIX}; "
                f"{DEFAULT_API_PREFIX} is hardcoded and ROUTERANKER_API_PREFIX is parsed but ignored."
            ),
        )
        diagnostics = [
            "Health and readiness are foundation-only; use domain endpoints for data availability.",
            "No frozen evidence is regenerated, moved, or deleted by this API.",
            "Provisional observations remain separate from frozen model evidence.",
        ]
        if frozen_end is None:
            diagnostics.append(
                "Frozen evidence end is unavailable because the preprocessing manifest could not be read."
            )
        if architecture.api_prefix_override_ignored:
            diagnostics.append(
                "Configured API prefix differs from the active canonical prefix; clients must use /api/v1."
            )
        if any(check.status == "warning" for check in checks):
            diagnostics.append("One or more configuration or hash checks reported a warning.")

        return SystemPipelineResponse(
            generated_at=datetime.now(timezone.utc),
            architecture=architecture,
            stages=stages,
            dependencies=dependencies,
            lineage=[
                "CTA daily bus ridership -> frozen raw history CSV -> historical analytics and replay.",
                "Frozen raw history -> P2 preprocessing manifest and features -> p2_rf_demand forecasts.",
                "Frozen evaluation report and prediction CSVs -> model performance API evidence.",
                "Provisional post-2026-07-31 observations -> provisional_raw analytics only.",
                "CTA Bus Tracker v3 -> normalized vehicle/prediction snapshots -> live analytics only; never model input.",
            ],
            model_contract=ModelContractSummaryResponse(
                selected_model="p2_rf_demand",
                feature_count=len(EXPECTED_FEATURES),
                feature_names=list(EXPECTED_FEATURES),
                forecast_horizon=FORECAST_HORIZON,
                frozen_evidence_end=frozen_end,
                live_telemetry_used_as_model_input=False,
            ),
            checks=checks,
            limitations=list(SYSTEM_LIMITATIONS),
            diagnostics=diagnostics,
        )
