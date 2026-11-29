"""HTTP tests for Pipeline & Architecture diagnostics."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.services.system_service import SystemPipelineService

EXPECTED_FEATURES = [
    "route",
    "day_of_week",
    "month",
    "is_weekend",
    "lag_1d_boardings",
    "lag_7d_boardings",
    "lag_14d_boardings",
    "lag_21d_boardings",
    "lag_28d_boardings",
    "seasonal_lag_observations",
    "past_four_same_weekdays_mean",
    "lag_28_available",
]


def test_system_pipeline_endpoint_is_registered(app: FastAPI) -> None:
    assert "/api/v1/system/pipeline" in set(app.openapi()["paths"])


def test_system_pipeline_reports_active_prefix_and_cors(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/system/pipeline")

    assert response.status_code == 200, response.text
    payload = response.json()
    architecture = payload["architecture"]
    assert architecture["active_api_prefix"] == "/api/v1"
    assert architecture["service"] == "routeranker-api"
    assert "http://localhost:5173" in architecture["cors_origins"]
    assert architecture["authentication"] == "none"
    assert architecture["root_health_aliases"] == ["/health", "/health/ready"]
    assert "/api/v1" in architecture["canonical_prefix_note"]


def test_system_pipeline_reports_pipeline_and_model_contract(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/system/pipeline")

    assert response.status_code == 200
    payload = response.json()
    stages = {item["stage"]: item for item in payload["stages"]}
    assert {
        "source_ingestion",
        "frozen_preprocessing",
        "historical_analytics",
        "model_serving",
        "frozen_evaluation",
        "api_delivery",
    } <= set(stages)
    assert all(item["status"] == "available" for item in stages.values())
    contract = payload["model_contract"]
    assert contract["selected_model"] == "p2_rf_demand"
    assert contract["feature_count"] == 12
    assert contract["feature_names"] == EXPECTED_FEATURES
    assert contract["forecast_horizon"] == 1
    assert contract["frozen_evidence_end"] == "2026-07-31"
    assert contract["live_telemetry_used_as_model_input"] is False
    assert len(payload["lineage"]) >= 5


def test_system_pipeline_exposes_diagnostics_without_credentials(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/system/pipeline")

    assert response.status_code == 200
    payload = response.json()
    assert payload["checks"]
    assert all(item["status"] == "ok" for item in payload["checks"])
    credential = next(
        item for item in payload["dependencies"] if item["name"] == "cta_bus_tracker_credential"
    )
    assert credential["status"] in {"configured", "missing"}
    assert credential["value"] == "server_side_environment"
    assert "presence only" in credential["detail"]
    assert any("foundation-only" in item for item in payload["limitations"])
    assert not any("api_key=" in str(item) for item in payload["dependencies"])


def test_pipeline_does_not_fabricate_frozen_end_without_manifest(
    tmp_path: Path,
) -> None:
    settings = replace(get_settings(), cta_processed_dir=tmp_path)
    report = SystemPipelineService(settings).report()

    assert report.model_contract.frozen_evidence_end is None
    check = next(
        item for item in report.checks if item.name == "contract.frozen_evidence_end"
    )
    assert check.status == "unavailable"
    assert any("preprocessing manifest" in item.lower() for item in report.diagnostics)
