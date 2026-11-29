"""HTTP tests for the evidence-only EDA endpoints."""

from __future__ import annotations

from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.schemas.eda import RoutePatternResponse
from app.services.eda_service import _highest_average_route

PATHS = {
    "/api/v1/eda/summary",
    "/api/v1/eda/trends",
    "/api/v1/eda/anomalies",
    "/api/v1/eda/correlations",
}


def test_eda_endpoints_are_registered(app: FastAPI) -> None:
    assert PATHS <= set(app.openapi()["paths"])


def test_summary_uses_frozen_observations_and_transparent_methods(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/eda/summary", params={"route_limit": 3})

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["dataset"] == "frozen_raw"
    assert payload["meta"]["frozen"] is True
    assert payload["meta"]["coverage_end"].endswith("2026-07-31")
    assert 0 < len(payload["route_patterns"]) <= 3
    assert payload["observation_count"] > 0
    assert {item["field"] for item in payload["descriptive_statistics"]} == {
        "route_avg_daily_rides",
        "route_total_rides",
        "observed_daily_route_rides",
        "network_daily_rides",
    }
    assert {item["code"] for item in payload["findings"]} >= {
        "route_count",
        "missing_route_day_count",
    }
    assert any("never imputed" in item for item in payload["limitations"])
    assert all(item["count"] > 0 for item in payload["descriptive_statistics"])


def test_trends_preserve_calendar_granularity_and_daily_seasonality(
    client: TestClient,
) -> None:
    response = client.get(
        "/api/v1/eda/trends", params={"granularity": "month", "route_limit": 3}
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["granularity"] == "month"
    assert payload["meta"]["frozen"] is True
    assert payload["series"]
    assert payload["day_of_week"]
    assert all(0 <= item["day_of_week"] <= 6 for item in payload["day_of_week"])
    assert any("No hourly seasonal claim" in item for item in payload["methodology"])


def test_anomalies_are_candidates_with_visible_bounds(client: TestClient) -> None:
    response = client.get(
        "/api/v1/eda/anomalies", params={"route_limit": 3, "limit": 5}
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["method"] == "route_specific_tukey_iqr"
    assert payload["iqr_multiplier"] == 1.5
    assert len(payload["anomalies"]) <= 5
    for item in payload["anomalies"]:
        assert item["direction"] in {"low", "high"}
        assert item["lower_bound"] <= item["upper_bound"]
        assert item["reason"]
    assert any("candidates for review" in item for item in payload["methodology"])


def test_correlations_report_status_instead_of_fabricated_coefficients(
    client: TestClient,
) -> None:
    response = client.get(
        "/api/v1/eda/correlations",
        params={"route_limit": 3, "min_observations": 30},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["min_observations"] == 30
    assert payload["routes_examined"] <= 3
    for item in payload["correlations"]:
        if item["status"] == "computed":
            assert -1.0 <= item["pearson_r"] <= 1.0
            assert item["aligned_days"] >= 30
        else:
            assert item["pearson_r"] is None
            assert item["reason"]
    assert any("not causal" in item for item in payload["methodology"])


def test_invalid_eda_queries_return_structured_validation_errors(
    client: TestClient,
) -> None:
    for path in (
        "/api/v1/eda/summary?dataset=unknown",
        "/api/v1/eda/trends?granularity=hour",
        "/api/v1/eda/correlations?min_observations=1",
    ):
        response = client.get(path)
        assert response.status_code == 422, path
        assert response.json()["code"] == "validation_error"


def test_highest_average_route_uses_stable_route_tiebreak() -> None:
    def pattern(route: str, average: float) -> RoutePatternResponse:
        return RoutePatternResponse(
            route=route,
            observed_days=2,
            coverage_fraction=1.0,
            total_rides=int(average * 2),
            avg_daily_rides=average,
            first_date=date(2026, 7, 30),
            last_date=date(2026, 7, 31),
        )

    assert _highest_average_route([pattern("79", 100.0), pattern("1", 100.0)]).route == "1"
    assert _highest_average_route([pattern("1", 90.0), pattern("79", 100.0)]).route == "79"
    assert _highest_average_route([]) is None
