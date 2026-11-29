"""HTTP tests for Phase 7 forecasting analytics and scenario integration."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Iterable

import pytest
from fastapi.testclient import TestClient

from app.api.v1.forecast import get_forecast_service
from app.api.v1.forecast_analytics import get_model_evaluation_repository
from app.api.v1.optimization import get_optimization_service
from app.core.config import Settings, get_settings
from app.main import create_app
from app.schemas.forecast_analytics import ScenarioWithForecastRequest
from app.services.analytics_service import AnalyticsService
from app.services.forecast import (
    ForecastUnavailableError,
    SuccessfulForecast,
    WithheldForecast,
)
from app.services.history import normalize_route
from app.services.model_evaluation import ModelEvaluationRepository
from app.services.optimization_service import OptimizationService

from forecast_analytics_fixtures import build_forecast_analytics_fixture

EXPECTED_PATHS = {
    "/api/v1/forecast",
    "/api/v1/forecast/support",
    "/api/v1/forecast/routes",
    "/api/v1/forecast/model/provenance",
    "/api/v1/forecast/model/metrics",
    "/api/v1/forecast/model/routes/{route}",
    "/api/v1/forecast/model/coverage",
    "/api/v1/forecast/model/actual-vs-predicted",
    "/api/v1/optimization/scenarios/with-forecast",
}


class FakeForecastService:
    def __init__(self) -> None:
        self.error: Exception | None = None
        self.calls: list[tuple[str, date]] = []

    def forecast(self, route: str, target_date: date) -> Any:
        normalized = normalize_route(route)
        self.calls.append((normalized, target_date))
        if self.error is not None:
            raise self.error
        if normalized == "999":
            return WithheldForecast(
                route=normalized,
                target_date=target_date,
                reason_code="unsupported_route",
                message="Route 999 is not supported by the frozen training data; no forecast was generated.",
            )
        return SuccessfulForecast(
            route=normalized,
            target_date=target_date,
            predicted_demand=412.37,
        )


@pytest.fixture()
def client(tmp_path: Path) -> Iterable[tuple[TestClient, FakeForecastService]]:
    fixture = build_forecast_analytics_fixture(tmp_path)
    settings: Settings = fixture.settings
    repository = ModelEvaluationRepository(fixture.repository_settings)
    forecast = FakeForecastService()
    analytics = AnalyticsService(settings)
    optimization = OptimizationService(settings, analytics)

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_model_evaluation_repository] = lambda: repository
    app.dependency_overrides[get_forecast_service] = lambda: forecast
    app.dependency_overrides[get_optimization_service] = lambda: optimization
    with TestClient(app, raise_server_exceptions=True) as test_client:
        yield test_client, forecast


def test_openapi_exposes_phase_7_paths(client: tuple[TestClient, FakeForecastService]) -> None:
    test_client, _ = client
    schema = test_client.get("/openapi.json").json()
    paths = {
        path
        for path in schema["paths"]
        if "/forecast" in path or "/optimization/scenarios/with-forecast" in path
    }
    assert paths == EXPECTED_PATHS


def test_support_reports_frozen_window_and_validated_horizon(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    response = test_client.get(
        "/api/v1/forecast/support",
        params={"target_date": "2026-07-15", "horizon": 1},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["supported"] is True
    assert payload["reason"] is None
    assert payload["horizon"] == 1
    assert payload["serving_window"] == {"start": "2024-08-01", "end": "2026-07-31"}
    assert any("one-day-ahead" in item for item in payload["provenance"]["limitations"])


def test_support_flags_date_outside_frozen_window_and_rejects_horizon_two(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    outside = test_client.get(
        "/api/v1/forecast/support", params={"target_date": "2026-08-01"}
    )
    assert outside.status_code == 200, outside.text
    assert outside.json()["supported"] is False
    assert outside.json()["reason"] == "date_outside_frozen_coverage"

    invalid = test_client.get(
        "/api/v1/forecast/support",
        params={"target_date": "2026-07-15", "horizon": 2},
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "validation_error"


def test_batch_forecasts_include_withheld_routes_and_coverage(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, forecast = client
    response = test_client.post(
        "/api/v1/forecast/routes",
        json={
            "routes": [" 1 ", "79", "999"],
            "target_date": "2026-07-15",
            "horizon": 1,
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert [item["status"] for item in payload["results"]] == ["ok", "ok", "withheld"]
    assert payload["results"][0]["predicted_demand"] == pytest.approx(412.37)
    assert payload["results"][2]["reason_code"] == "unsupported_route"
    assert payload["coverage"] == {
        "requested_routes": 3,
        "successful_routes": 2,
        "withheld_routes": 1,
        "unavailable_routes": ["999"],
    }
    assert [call[0] for call in forecast.calls] == ["1", "79", "999"]


def test_batch_rejects_duplicate_routes_and_outside_dates(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    duplicate = test_client.post(
        "/api/v1/forecast/routes",
        json={"routes": ["1", " 1 "], "target_date": "2026-07-15"},
    )
    assert duplicate.status_code == 422
    assert duplicate.json()["code"] == "validation_error"

    outside = test_client.post(
        "/api/v1/forecast/routes",
        json={"routes": ["1"], "target_date": "2026-08-01"},
    )
    assert outside.status_code == 422
    assert outside.json()["code"] == "validation_error"


def test_batch_maps_forecast_unavailability_to_structured_503(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, forecast = client
    forecast.error = ForecastUnavailableError("model unavailable")

    response = test_client.post(
        "/api/v1/forecast/routes",
        json={"routes": ["1"], "target_date": "2026-07-15"},
    )

    assert response.status_code == 503
    payload = response.json()
    assert payload["code"] == "service_unavailable"
    assert payload["detail"] == "Forecast service is unavailable"


def test_metrics_endpoint_returns_reported_values(client: tuple[TestClient, FakeForecastService]) -> None:
    test_client, _ = client
    response = test_client.get("/api/v1/forecast/model/metrics", params={"split": "test"})

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["split"] == "test"
    assert payload["model_id"] == "p2_rf_demand"
    assert payload["policy"] == "p2"
    assert payload["target_rows"] == 7014
    assert payload["scored_rows"] == 6542
    assert payload["withheld_rows"] == 472
    assert payload["mae"] == pytest.approx(407.563350117166)
    assert payload["rmse"] == pytest.approx(686.7665507614576)
    assert payload["wape_percent"] == pytest.approx(7.853591861051413)
    assert payload["wape_valid"] is True


def test_route_metrics_endpoint_uses_frozen_route_row(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    response = test_client.get(
        "/api/v1/forecast/model/routes/X9", params={"split": "validation"}
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["route"] == "X9"
    assert payload["availability"] == "scored"
    assert payload["mae"] == pytest.approx(394.42188377145237)
    assert payload["rmse"] == pytest.approx(533.588649736696)
    assert payload["wape_percent"] == pytest.approx(6.726764939570713)


def test_unknown_evaluation_route_returns_structured_404(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    response = test_client.get(
        "/api/v1/forecast/model/routes/999", params={"split": "validation"}
    )

    assert response.status_code == 404
    payload = response.json()
    assert payload["code"] == "not_found"
    assert "999" in payload["detail"]


def test_coverage_endpoint_reports_partial_and_complete_routes(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    response = test_client.get(
        "/api/v1/forecast/model/coverage", params={"split": "validation"}
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["target_routes"] == 3
    assert payload["complete_routes"] == 1
    assert payload["partial_routes"] == 2
    assert payload["unavailable_routes"] == 0
    by_route = {item["route"]: item for item in payload["routes"]}
    assert by_route["79"]["availability"] == "complete"
    assert by_route["1"]["withheld_reasons"] == "lag_1d_boardings:8"


def test_actual_vs_predicted_returns_frozen_rows_and_withholding(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    response = test_client.get(
        "/api/v1/forecast/model/actual-vs-predicted",
        params={"split": "test", "route": "1"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["route"] == "1"
    assert payload["window"] == {"start": "2026-06-01", "end": "2026-06-02"}
    assert payload["row_count"] == 2
    assert payload["total_matching_rows"] == 2
    assert payload["truncated"] is False
    assert payload["rows"][0]["actual_rides"] == pytest.approx(1079.0)
    assert payload["rows"][0]["predicted_demand"] is None
    assert payload["rows"][0]["eligible"] is False
    assert payload["rows"][0]["withhold_reason"] == "lag_1d_boardings,lag_7d_boardings"
    assert payload["rows"][1]["predicted_demand"] == pytest.approx(1290.8052801241624)


def test_actual_vs_predicted_limit_reports_truncation(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    response = test_client.get(
        "/api/v1/forecast/model/actual-vs-predicted",
        params={"split": "test", "route": "1", "limit": 1},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["row_count"] == 1
    assert payload["total_matching_rows"] == 2
    assert payload["truncated"] is True


def test_provenance_exposes_verified_artifacts_and_split_ranges(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    response = test_client.get("/api/v1/forecast/model/provenance")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["selected_model"] == "p2_rf_demand"
    assert payload["selected_policy"] == "P2"
    assert payload["contract_version"] == "cta_v38_ml_v1"
    assert payload["selection_basis"]["test_used_for_selection"] is False
    assert payload["source_fingerprint"]["mismatch_documented"] is True
    assert payload["split_ranges"]["matched"]["test"] == {
        "start": "2026-06-01",
        "end": "2026-07-31",
    }
    filenames = {item["filename"] for item in payload["artifacts"]}
    assert "training_evaluation_report.json" in filenames
    assert "test_predictions.csv" in filenames
    assert all(len(item["sha256"]) == 64 for item in payload["artifacts"])


def test_scenario_integration_keeps_prediction_separate_from_observed(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, forecast = client
    payload = ScenarioWithForecastRequest(
        route="1",
        start_date=date(2026, 7, 30),
        end_date=date(2026, 7, 31),
        frequency_multiplier=1.5,
        forecast_date=date(2026, 7, 15),
    ).model_dump(mode="json")

    response = test_client.post("/api/v1/optimization/scenarios/with-forecast", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["prediction_role"] == "forecast_prediction_not_observed_ridership"
    assert body["scenario"]["demand"] is not None
    assert body["scenario"]["demand"]["total_rides"] == 1981
    assert body["scenario"]["service_comparison"]["avg_daily_rides"] == pytest.approx(990.5)
    assert body["forecast"]["status"] == "ok"
    assert body["forecast"]["predicted_demand"] == pytest.approx(412.37)
    assert body["forecast"]["model_id"] == "p2_rf_demand"
    assert any("observed-only" in item for item in body["interpretation"])
    assert forecast.calls == [("1", date(2026, 7, 15))]


def test_scenario_integration_rejects_unvalidated_horizon(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, _ = client
    response = test_client.post(
        "/api/v1/optimization/scenarios/with-forecast",
        json={
            "route": "1",
            "date": "2026-07-30",
            "trip_delta": 5,
            "forecast_date": "2026-07-15",
            "horizon": 2,
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_scenario_integration_validates_forecast_date_before_scenario(
    client: tuple[TestClient, FakeForecastService],
) -> None:
    test_client, forecast = client

    class ForbiddenOptimizationService:
        def scenario(self, payload: Any) -> Any:
            raise AssertionError("scenario must not run for an out-of-coverage forecast date")

    test_client.app.dependency_overrides[get_optimization_service] = (
        lambda: ForbiddenOptimizationService()
    )
    response = test_client.post(
        "/api/v1/optimization/scenarios/with-forecast",
        json={
            "route": "1",
            "date": "2026-07-30",
            "trip_delta": 5,
            "forecast_date": "2026-08-01",
        },
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert "forecast_date" in body["detail"]
    assert forecast.calls == []
