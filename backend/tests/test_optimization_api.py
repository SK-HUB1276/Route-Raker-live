"""HTTP tests for the v1 route optimization endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import pytest
from fastapi.testclient import TestClient

from app.api.v1.analytics import get_analytics_service
from app.api.v1.optimization import get_optimization_service
from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.analytics_service import AnalyticsService
from app.services.optimization_schedule_repository import SCHEDULED_SERVICE_FILENAME
from app.services.optimization_service import OptimizationService

from optimization_fixtures import (
    GAP_RIDERSHIP_ROWS,
    GAP_SCHEDULE_ROWS,
    SCHEDULE_ROWS,
    build_optimization_settings,
)

OPTIMIZATION_PATHS = {
    "/api/v1/optimization/demand-bands",
    "/api/v1/optimization/routes/{route}/summary",
    "/api/v1/optimization/opportunities",
    "/api/v1/optimization/scenarios",
    "/api/v1/optimization/scenarios/with-forecast",
}


def _client(settings: Settings) -> TestClient:
    app = create_app(settings)
    analytics = AnalyticsService(settings)
    optimization = OptimizationService(settings, analytics)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_analytics_service] = lambda: analytics
    app.dependency_overrides[get_optimization_service] = lambda: optimization
    return TestClient(app, raise_server_exceptions=True)


@pytest.fixture()
def client(tmp_path: Path) -> Iterable[TestClient]:
    with _client(build_optimization_settings(tmp_path)) as test_client:
        yield test_client


def _summary(
    client: TestClient,
    route: str,
    *,
    start: str = "2026-07-30",
    end: str = "2026-07-31",
) -> dict[str, Any]:
    response = client.get(
        f"/api/v1/optimization/routes/{route}/summary",
        params={"start_date": start, "end_date": end},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _scenario(client: TestClient, payload: dict[str, Any]) -> dict[str, Any]:
    response = client.post("/api/v1/optimization/scenarios", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_openapi_exposes_optimization_endpoints(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    paths = {path for path in schema["paths"] if "/optimization/" in path}

    assert paths == OPTIMIZATION_PATHS


def test_route_summary_uses_real_ridership_and_schedule(client: TestClient) -> None:
    payload = _summary(client, "1")

    assert payload["route"] == "1"
    assert payload["window"] == {"start": "2026-07-30", "end": "2026-07-31"}
    assert payload["status"] == "ready"
    assert payload["demand"] is not None
    assert payload["demand"]["total_rides"] == 1_981
    assert payload["demand"]["avg_daily_rides"] == pytest.approx(990.5)
    assert payload["demand_score"] == pytest.approx(0.0)
    assert payload["demand_band"] == "low_demand"
    assert payload["forecast_route_supported"] is True
    assert payload["schedule"]["availability"] == "available"
    assert payload["schedule"]["observation_days"] == 2
    assert payload["schedule"]["expected_days"] == 2
    assert payload["schedule"]["avg_scheduled_trips"] == pytest.approx(59.0)
    assert payload["schedule"]["avg_scheduled_service_hours"] == pytest.approx(
        33.333333333333336
    )
    assert payload["service_comparison"]["aligned_days"] == 2
    assert payload["service_comparison"]["avg_daily_rides"] == pytest.approx(990.5)
    assert payload["service_comparison"]["avg_scheduled_trips"] == pytest.approx(59.0)
    assert payload["service_comparison"]["rides_per_scheduled_trip"] == pytest.approx(
        990.5 / 59.0
    )
    assert payload["service_gap_signal"] == "none"


def test_demand_bands_identify_high_and_low_routes(client: TestClient) -> None:
    response = client.get(
        "/api/v1/optimization/demand-bands",
        params={"start_date": "2026-07-30", "end_date": "2026-07-31"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()

    assert [item["route"] for item in payload["high_demand"]] == ["79"]
    assert [item["route"] for item in payload["low_demand"]] == ["1"]
    assert [item["route"] for item in payload["typical"]] == ["X9"]
    assert payload["high_demand"][0]["avg_daily_rides"] == pytest.approx(17_540.5)
    assert any("real observed daily rides" in item for item in payload["assumptions"])


def test_service_gap_signal_uses_real_rows_without_fabrication(tmp_path: Path) -> None:
    settings = build_optimization_settings(
        tmp_path,
        ridership_rows=GAP_RIDERSHIP_ROWS,
        schedule_rows=GAP_SCHEDULE_ROWS,
    )
    with _client(settings) as test_client:
        payload = _summary(test_client, "9")

    assert payload["demand_band"] == "high_demand"
    assert payload["schedule"]["avg_scheduled_trips"] == pytest.approx(335.0)
    assert payload["service_gap_signal"] == "high_demand_low_scheduled_trips"
    assert payload["service_comparison"]["rides_per_scheduled_trip"] == pytest.approx(
        17_757.0 / 335.0
    )


def test_opportunities_are_deterministically_ranked(client: TestClient) -> None:
    response = client.get(
        "/api/v1/optimization/opportunities",
        params={
            "start_date": "2026-07-30",
            "end_date": "2026-07-31",
            "metric": "avg_daily_rides",
            "limit": 3,
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    opportunities = payload["opportunities"]

    assert [item["rank"] for item in opportunities] == [1, 2, 3]
    assert [item["route"] for item in opportunities] == ["X9", "79", "1"]
    assert [item["opportunity_score"] for item in opportunities] == pytest.approx(
        [80.0, 75.0, 0.0]
    )
    assert opportunities[0]["service_gap_signal"] == "high_utilization_low_frequency"
    assert all(item["rides_per_scheduled_trip"] is not None for item in opportunities)
    assert len(payload["meta"]["source_hash"]) == 64


def test_frequency_multiplier_scales_verified_schedule_only(client: TestClient) -> None:
    payload = _scenario(
        client,
        {
            "route": "1",
            "start_date": "2026-07-30",
            "end_date": "2026-07-31",
            "frequency_multiplier": 1.5,
        },
    )

    assert payload["status"] == "simulated"
    assert payload["baseline"]["scheduled_trips"] == pytest.approx(59.0)
    assert payload["baseline"]["scheduled_service_hours"] == pytest.approx(
        33.333333333333336
    )
    assert payload["proposed"]["scheduled_trips"] == pytest.approx(88.5)
    assert payload["proposed"]["scheduled_service_hours"] == pytest.approx(50.0)
    assert payload["change"]["scheduled_trips_abs"] == pytest.approx(29.5)
    assert payload["change"]["scheduled_trips_pct"] == pytest.approx(50.0)
    assert payload["change"]["scheduled_service_hours_abs"] == pytest.approx(
        16.666666666666664
    )
    assert payload["change"]["scheduled_service_hours_pct"] == pytest.approx(50.0)
    assert payload["capacity_change"] is None
    assert any("capacity_change" in item for item in payload["unavailable_estimates"])
    assert any("hypothetical" in item for item in payload["limitations"])
    assert any("frequency_multiplier" in item for item in payload["assumptions"])


def test_trip_delta_scales_trips_and_service_hours(client: TestClient) -> None:
    increase = _scenario(
        client,
        {
            "route": "X9",
            "date": "2026-07-30",
            "trip_delta": 102,
        },
    )
    decrease = _scenario(
        client,
        {
            "route": "X9",
            "date": "2026-07-30",
            "trip_delta": -51,
        },
    )

    assert increase["proposed"]["scheduled_trips"] == pytest.approx(204.0)
    assert increase["proposed"]["scheduled_service_hours"] == pytest.approx(310.3)
    assert increase["change"]["scheduled_trips_pct"] == pytest.approx(100.0)
    assert decrease["proposed"]["scheduled_trips"] == pytest.approx(51.0)
    assert decrease["change"]["scheduled_trips_abs"] == pytest.approx(-51.0)
    assert decrease["change"]["scheduled_trips_pct"] == pytest.approx(-50.0)


def test_single_date_scenario_sets_one_day_window(client: TestClient) -> None:
    payload = _scenario(
        client,
        {"route": "79", "date": "2026-07-31", "frequency_multiplier": 0.5},
    )

    assert payload["window"] == {"start": "2026-07-31", "end": "2026-07-31"}
    assert payload["baseline"]["observation_days"] == 1
    assert payload["change"]["scheduled_trips_pct"] == pytest.approx(-50.0)


def test_invalid_routes_and_parameters_return_structured_errors(
    client: TestClient,
) -> None:
    unknown_summary = client.get(
        "/api/v1/optimization/routes/999/summary",
        params={"start_date": "2026-07-30", "end_date": "2026-07-31"},
    )
    unknown_scenario = client.post(
        "/api/v1/optimization/scenarios",
        json={"route": "999", "date": "2026-07-30", "frequency_multiplier": 2.0},
    )
    inverted = client.get(
        "/api/v1/optimization/routes/1/summary",
        params={"start_date": "2026-07-31", "end_date": "2026-07-30"},
    )
    nonpositive_delta = client.post(
        "/api/v1/optimization/scenarios",
        json={"route": "1", "date": "2026-07-30", "trip_delta": -200},
    )

    for response in (unknown_summary, unknown_scenario, inverted, nonpositive_delta):
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "validation_error"


def test_zero_negative_and_conflicting_frequency_inputs(client: TestClient) -> None:
    zero = client.post(
        "/api/v1/optimization/scenarios",
        json={"route": "1", "date": "2026-07-30", "frequency_multiplier": 0},
    )
    negative = client.post(
        "/api/v1/optimization/scenarios",
        json={"route": "1", "date": "2026-07-30", "frequency_multiplier": -1},
    )
    both = client.post(
        "/api/v1/optimization/scenarios",
        json={
            "route": "1",
            "date": "2026-07-30",
            "frequency_multiplier": 2.0,
            "trip_delta": 1,
        },
    )
    neither = client.post(
        "/api/v1/optimization/scenarios",
        json={"route": "1", "date": "2026-07-30"},
    )
    inverted_constraints = client.post(
        "/api/v1/optimization/scenarios",
        json={
            "route": "1",
            "date": "2026-07-30",
            "frequency_multiplier": 2.0,
            "min_scheduled_trips": 100,
            "max_scheduled_trips": 50,
        },
    )
    violated_constraint = client.post(
        "/api/v1/optimization/scenarios",
        json={
            "route": "1",
            "date": "2026-07-30",
            "frequency_multiplier": 1.5,
            "min_scheduled_trips": 100,
        },
    )

    for response in (zero, negative, both, neither, inverted_constraints):
        assert response.status_code == 422, response.text
    assert violated_constraint.status_code == 422
    assert violated_constraint.json()["code"] == "validation_error"


def test_missing_schedule_data_returns_explicit_insufficient_status(tmp_path: Path) -> None:
    settings = build_optimization_settings(tmp_path, schedule_rows=())
    with _client(settings) as test_client:
        summary = _summary(test_client, "1")
        scenario = _scenario(
            test_client,
            {"route": "1", "date": "2026-07-30", "frequency_multiplier": 2.0},
        )

    assert summary["status"] == "insufficient_data"
    assert summary["schedule"]["availability"] == "unavailable"
    assert summary["schedule"]["reason"] == "route_not_in_schedule_source"
    assert summary["service_comparison"]["availability"] == "unavailable"
    assert summary["service_gap_signal"] == "unavailable"
    assert scenario["status"] == "insufficient_schedule_data"
    assert scenario["baseline"]["scheduled_trips"] is None
    assert scenario["proposed"]["scheduled_service_hours"] is None
    assert scenario["change"]["scheduled_trips_pct"] is None
    assert scenario["capacity_change"] is None


def test_schedule_provenance_is_verified_and_reported(client: TestClient) -> None:
    payload = _summary(client, "79")
    provenance = payload["schedule_provenance"]

    assert provenance["manifest_verified"] is True
    assert len(provenance["source_hash"]) == 64
    assert len(provenance["manifest_hash"]) == 64
    assert provenance["row_count"] == 6
    assert provenance["coverage_start"] == "2026-07-30"
    assert provenance["coverage_end"] == "2026-07-31"
    assert provenance["source_snapshots"] == ["mdb-389-202607110020"]
    assert any("frequencies.txt" in item for item in provenance["limitations"])
    assert payload["meta"]["source"] == "cta_ridership_raw:frozen"
    assert payload["meta"]["dataset"] == "frozen_raw"


def test_hash_mismatch_is_structured_data_error(tmp_path: Path) -> None:
    settings = build_optimization_settings(tmp_path)
    schedule_path = settings.cta_processed_dir / SCHEDULED_SERVICE_FILENAME
    schedule_path.write_bytes(schedule_path.read_bytes() + b"\n")
    with _client(settings) as test_client:
        response = test_client.get(
            "/api/v1/optimization/routes/1/summary",
            params={"start_date": "2026-07-30", "end_date": "2026-07-31"},
        )

    assert response.status_code == 503
    assert response.json()["code"] == "analytics_data_unavailable"


def test_schedule_only_route_has_no_fabricated_demand_score(tmp_path: Path) -> None:
    schedule_only_route = (
        "169",
        "2026-07-30",
        59,
        33.333333333333336,
        "True",
        "mdb-389-202607110020",
        "2026-07-11",
    )
    settings = build_optimization_settings(
        tmp_path, schedule_rows=SCHEDULE_ROWS + (schedule_only_route,)
    )
    with _client(settings) as test_client:
        payload = _summary(test_client, "169")

    assert payload["status"] == "insufficient_data"
    assert payload["demand"] is None
    assert payload["demand_score"] is None
    assert payload["demand_band"] == "unavailable"
    assert payload["schedule"]["availability"] == "available"
