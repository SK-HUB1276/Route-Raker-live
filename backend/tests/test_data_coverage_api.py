"""HTTP tests for the unified Data & Coverage endpoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

DATASETS = {"frozen_raw", "p2_features", "provisional_raw"}
ARTIFACT_ROLES = {
    "frozen_history",
    "preprocessing_manifest",
    "p2_features",
    "selected_model",
    "serving_bundle",
    "feature_contract",
    "training_report",
}


def test_data_coverage_endpoint_is_registered(app: FastAPI) -> None:
    assert "/api/v1/data-coverage" in set(app.openapi()["paths"])


def test_data_coverage_separates_frozen_and_provisional_data(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/data-coverage")

    assert response.status_code == 200, response.text
    payload = response.json()
    datasets = {item["dataset"]: item for item in payload["datasets"]}
    assert set(datasets) == DATASETS
    assert datasets["frozen_raw"]["frozen"] is True
    assert datasets["p2_features"]["frozen"] is True
    assert datasets["provisional_raw"]["frozen"] is False
    assert all(item["status"] == "available" for item in datasets.values())
    assert all(item["source_hash"] for item in datasets.values())
    assert payload["frozen_window"]["end"] == "2026-07-31"
    assert datasets["frozen_raw"]["coverage_end"] == "2026-07-31"
    assert datasets["provisional_raw"]["coverage_start"] > "2026-07-31"


def test_artifact_inventory_reports_verified_frozen_hashes(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/data-coverage")

    assert response.status_code == 200
    payload = response.json()
    artifacts = {item["role"]: item for item in payload["artifacts"]}
    assert ARTIFACT_ROLES <= set(artifacts)
    assert all(item["present"] for item in artifacts.values())
    for role in (
        "frozen_history",
        "preprocessing_manifest",
        "p2_features",
        "selected_model",
        "serving_bundle",
        "feature_contract",
        "training_report",
    ):
        assert artifacts[role]["hash_matches"] is True, role
    assert not any("hash does not match" in item for item in payload["diagnostics"])


def test_route_catalog_and_sources_are_present_without_secret_values(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/data-coverage")

    assert response.status_code == 200
    payload = response.json()
    assert payload["route_catalog"]["status"] == "available"
    assert payload["route_catalog"]["known_route_count"] > 0
    assert len(payload["route_catalog"]["known_routes_sample"]) <= 20
    sources = payload["sources"]
    assert sources["cta_bus_tracker"].startswith("https://")
    assert sources["cta_bus_tracker_credential"] in {"configured", "not_configured"}
    assert all("key" not in value.lower() for key, value in sources.items() if key != "cta_bus_tracker_credential")
