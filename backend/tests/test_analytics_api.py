"""HTTP tests for the v1 historical analytics endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import pytest
from fastapi.testclient import TestClient

from app.api.v1.analytics import get_analytics_service
from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.analytics_service import AnalyticsService

from analytics_fixtures import FROZEN_ROWS, build_analytics_settings

META_FIELDS = {
    "generated_at",
    "as_of",
    "source",
    "source_updated_at",
    "source_hash",
    "freshness",
    "coverage_start",
    "coverage_end",
    "dataset",
    "frozen",
    "row_count",
    "route_count",
    "metric_definition",
    "exclusions",
    "excluded_routes",
    "limitations",
}


def _client(settings: Settings) -> TestClient:
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_analytics_service] = lambda: AnalyticsService(settings)
    return TestClient(app, raise_server_exceptions=True)


@pytest.fixture()
def client(tmp_path: Path) -> Iterable[TestClient]:
    with _client(build_analytics_settings(tmp_path)) as test_client:
        yield test_client


def _all_endpoints() -> list[tuple[str, dict[str, object]]]:
    return [
        ("/api/v1/analytics/routes", {}),
        ("/api/v1/analytics/routes/ranking", {}),
        ("/api/v1/analytics/routes/extremes", {}),
        ("/api/v1/analytics/temporal/series", {}),
        ("/api/v1/analytics/temporal/day-of-week", {}),
        ("/api/v1/analytics/temporal/peak-periods", {}),
        (
            "/api/v1/analytics/routes/compare",
            {"routes": ["1", "79"], "start_date": "2024-08-08", "end_date": "2024-08-14"},
        ),
        ("/api/v1/analytics/network/summary", {}),
        ("/api/v1/analytics/network/trends", {}),
        ("/api/v1/analytics/network/contribution", {}),
        ("/api/v1/analytics/quality/report", {}),
    ]


def test_openapi_exposes_eleven_analytics_endpoints(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    analytics_paths = [path for path in schema["paths"] if "/analytics/" in path]

    assert len(analytics_paths) == 11


@pytest.mark.parametrize("path,params", _all_endpoints())
def test_each_endpoint_returns_strict_meta(
    client: TestClient, path: str, params: dict[str, object]
) -> None:
    response = client.get(path, params=params)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert META_FIELDS <= payload["meta"].keys()
    assert len(payload["meta"]["source_hash"]) == 64
    assert payload["meta"]["dataset"] == "frozen_raw"
    assert payload["meta"]["frozen"] is True
    assert payload["meta"]["limitations"]
    assert payload["meta"]["coverage_start"] == params.get("start_date", "2024-08-01")
    assert payload["meta"]["coverage_end"] == params.get("end_date", "2026-07-31")


def test_route_summaries_default_to_observed_days(client: TestClient) -> None:
    response = client.get(
        "/api/v1/analytics/routes",
        params={"start_date": "2024-08-01", "end_date": "2024-08-02"},
    )

    assert response.status_code == 200
    assert len(response.json()["routes"]) > 0


def test_missing_required_compare_routes_returns_validation_error(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/analytics/routes/compare")

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


@pytest.mark.parametrize(
    "path,params",
    [
        ("/api/v1/analytics/routes", {"dataset": "unknown"}),
        ("/api/v1/analytics/routes", {"start_date": "2024-08-14", "end_date": "2024-08-01"}),
        ("/api/v1/analytics/routes/ranking", {"limit": 0}),
        ("/api/v1/analytics/routes/ranking", {"metric": "model_score"}),
        ("/api/v1/analytics/network/summary", {"dataset": "provisional_raw", "start_date": "2024-08-01"}),
        (
            "/api/v1/analytics/routes/compare",
            {"routes": ["1", "79", "X9", "2", "3", "4"]},
        ),
    ],
)
def test_invalid_queries_return_422(
    client: TestClient, path: str, params: dict[str, object]
) -> None:
    response = client.get(path, params=params)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_hourly_peak_granularity_is_rejected_with_limitation(
    client: TestClient,
) -> None:
    response = client.get(
        "/api/v1/analytics/temporal/peak-periods", params={"granularity": "hour"}
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert "hourly ridership is unavailable" in response.json()["detail"]


def test_unknown_route_is_excluded_and_not_zero_filled(client: TestClient) -> None:
    response = client.get(
        "/api/v1/analytics/routes",
        params={"routes": ["999"], "start_date": "2024-08-01", "end_date": "2024-08-14"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["routes"] == []
    assert payload["meta"]["excluded_routes"] == [
        {"route": "999", "reason": "unknown_route", "observed_days": 0}
    ]


def test_empty_window_returns_empty_result_with_coverage(client: TestClient) -> None:
    response = client.get(
        "/api/v1/analytics/routes",
        params={"routes": ["1"], "start_date": "2024-08-03", "end_date": "2024-08-03"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["routes"] == []
    assert payload["meta"]["row_count"] == 0
    assert payload["meta"]["coverage_start"] == "2024-08-03"
    assert payload["meta"]["coverage_end"] == "2024-08-03"
    assert payload["meta"]["excluded_routes"][0]["reason"] == "no_observations_in_window"


def test_compare_uses_explicit_consistent_windows_and_reports_missing_dates(
    client: TestClient,
) -> None:
    response = client.get(
        "/api/v1/analytics/routes/compare",
        params={
            "routes": ["1", "79"],
            "start_date": "2024-08-08",
            "end_date": "2024-08-14",
            "baseline_start_date": "2024-08-01",
            "baseline_end_date": "2024-08-07",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["current_window"] == {
        "start": "2024-08-08",
        "end": "2024-08-14",
    }
    assert payload["baseline_window"] == {
        "start": "2024-08-01",
        "end": "2024-08-07",
    }
    assert all(
        "2024-08-08" <= point["period_start"] <= "2024-08-14"
        for point in payload["series"]
    )
    assert "2024-08-10" in payload["missing_dates"]
    assert next(item for item in payload["growth"] if item["route"] == "79")[
        "direction"
    ] == "decline"


def test_quality_report_allows_duplicate_and_invalid_rows(tmp_path: Path) -> None:
    settings = build_analytics_settings(tmp_path, raw_rows=(*FROZEN_ROWS, FROZEN_ROWS[0]))
    raw_path = tmp_path / "history" / "cta_ridership.csv"
    raw_path.write_text(
        raw_path.read_text(encoding="utf-8") + '"1","08/15/2024","Q","990"\n',
        encoding="utf-8",
    )

    with _client(settings) as test_client:
        response = test_client.get("/api/v1/analytics/quality/report")

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["duplicate_key_count"] == 1
    assert payload["summary"]["invalid_row_count"] == 1
    assert payload["duplicate_keys"][0]["route"] == "1"


def test_upstream_read_failure_returns_structured_503(tmp_path: Path) -> None:
    settings = build_analytics_settings(tmp_path)
    (tmp_path / "history" / "cta_ridership.csv").unlink()

    with _client(settings) as test_client:
        response = test_client.get("/api/v1/analytics/network/summary")

    assert response.status_code == 503
    assert response.json()["code"] == "analytics_data_unavailable"


def test_responses_contain_no_tracker_telemetry_or_credentials(
    client: TestClient,
) -> None:
    for path, params in _all_endpoints():
        text = client.get(path, params=params).text.lower()
        for forbidden in (
            "vehicle_id",
            "route_id",
            "destination",
            "predictions",
            "api_key",
            "cta_bus_tracker_api_key",
        ):
            assert forbidden not in text, (path, forbidden)
