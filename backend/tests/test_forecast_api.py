"""API integration tests for POST /api/v1/forecast using controlled fakes."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.forecast import get_forecast_service
from app.schemas.forecast import ForecastSuccessResponse, ForecastWithheldResponse
from app.services.forecast import (
    ForecastRequestError,
    ForecastUnavailableError,
    SuccessfulForecast,
    WithheldForecast,
)

TARGET = date(2026, 7, 15)
VALID_REQUEST = {"route": "1", "target_date": TARGET.isoformat()}


class FakeForecastService:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[str, date]] = []

    def forecast(self, route: str, target_date: date) -> Any:
        self.calls.append((route, target_date))
        if self.error is not None:
            raise self.error
        return self.result


def _success() -> SuccessfulForecast:
    return SuccessfulForecast(
        route="1", target_date=TARGET, predicted_demand=321.75
    )


def _withheld() -> WithheldForecast:
    return WithheldForecast(
        route="1",
        target_date=TARGET,
        reason_code="lag_1d_boardings",
        message="Required historical ridership observations are unavailable for this route and target date; no forecast was generated.",
    )


def _override(app: FastAPI, service: FakeForecastService) -> None:
    app.dependency_overrides[get_forecast_service] = lambda: service


def test_successful_forecast_response(app: FastAPI, client: TestClient) -> None:
    service = FakeForecastService(result=_success())
    _override(app, service)

    response = client.post(
        "/api/v1/forecast", json={"route": " 1 ", "target_date": TARGET.isoformat()}
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "status": "ok",
        "route": "1",
        "target_date": TARGET.isoformat(),
        "predicted_demand": 321.75,
        "model_id": "p2_rf_demand",
        "forecast_horizon": 1,
    }
    ForecastSuccessResponse.model_validate(payload)
    assert service.calls == [("1", TARGET)]


def test_withheld_forecast_response(app: FastAPI, client: TestClient) -> None:
    service = FakeForecastService(result=_withheld())
    _override(app, service)

    response = client.post("/api/v1/forecast", json=VALID_REQUEST)

    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "status": "withheld",
        "route": "1",
        "target_date": TARGET.isoformat(),
        "reason_code": "lag_1d_boardings",
        "message": _withheld().message,
    }
    assert "predicted_demand" not in payload
    ForecastWithheldResponse.model_validate(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"target_date": TARGET.isoformat()},
        {"route": "1"},
        {"route": "1", "target_date": "07/15/2026"},
        {"route": "1", "target_date": "2026-02-30"},
        {"route": "   ", "target_date": TARGET.isoformat()},
        {"route": 1, "target_date": TARGET.isoformat()},
        {**VALID_REQUEST, "model": "p1_rf_demand"},
    ],
)
def test_malformed_requests_return_structured_422(
    app: FastAPI, client: TestClient, payload: dict[str, Any]
) -> None:
    service = FakeForecastService(result=_success())
    _override(app, service)

    response = client.post("/api/v1/forecast", json=payload)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert service.calls == []


def test_out_of_coverage_request_returns_422(app: FastAPI, client: TestClient) -> None:
    service = FakeForecastService(
        error=ForecastRequestError("target date is outside frozen coverage")
    )
    _override(app, service)

    response = client.post("/api/v1/forecast", json=VALID_REQUEST)

    assert response.status_code == 422
    assert response.json() == {
        "detail": "target date is outside frozen coverage",
        "code": "validation_error",
    }


def test_prediction_failure_returns_503(app: FastAPI, client: TestClient) -> None:
    service = FakeForecastService(error=ForecastUnavailableError("simulated failure"))
    _override(app, service)

    response = client.post("/api/v1/forecast", json=VALID_REQUEST)

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Forecast service is unavailable",
        "code": "service_unavailable",
    }


def test_initialization_failure_returns_503(client: TestClient, monkeypatch) -> None:
    def _fail(_settings: Any) -> Any:
        raise ForecastUnavailableError("simulated artifact hash mismatch")

    monkeypatch.setattr("app.api.v1.forecast.get_forecast_context", _fail)

    response = client.post("/api/v1/forecast", json=VALID_REQUEST)

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Forecast service is unavailable",
        "code": "service_unavailable",
    }


def test_openapi_registers_forecast_endpoint(app: FastAPI) -> None:
    paths = app.openapi()["paths"]

    assert "/api/v1/forecast" in paths
    operation = paths["/api/v1/forecast"]["post"]
    assert operation["tags"] == ["forecast"]
    assert "requestBody" in operation


def test_existing_health_endpoints_remain_functional(client: TestClient) -> None:
    liveness = client.get("/health")
    readiness = client.get("/api/v1/health/ready")

    assert liveness.status_code == 200
    assert liveness.json()["status"] == "ok"
    assert readiness.status_code == 200
    assert readiness.json()["status"] == "ready"
