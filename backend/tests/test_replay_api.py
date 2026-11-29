"""HTTP tests for the v1 historical ridership replay endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import pytest
from fastapi.testclient import TestClient

from app.api.v1.analytics import get_analytics_service
from app.api.v1.replay import get_replay_service
from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.analytics_service import AnalyticsService
from app.services.replay_service import ReplayService

from analytics_fixtures import build_analytics_settings

REPLAY_PATHS = {
    "/api/v1/replay/sessions",
    "/api/v1/replay/sessions/{session_id}",
    "/api/v1/replay/sessions/{session_id}/control",
    "/api/v1/replay/sessions/{session_id}/data",
    "/api/v1/replay/sessions/{session_id}/statistics",
    "/api/v1/replay/compare",
}


def _client(settings: Settings) -> TestClient:
    app = create_app(settings)
    analytics = AnalyticsService(settings)
    replay = ReplayService(settings, analytics)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_analytics_service] = lambda: analytics
    app.dependency_overrides[get_replay_service] = lambda: replay
    return TestClient(app, raise_server_exceptions=True)


@pytest.fixture()
def client(tmp_path: Path) -> Iterable[TestClient]:
    with _client(build_analytics_settings(tmp_path)) as test_client:
        yield test_client


def _create(
    client: TestClient,
    *,
    start_date: str = "2024-08-01",
    end_date: str = "2024-08-14",
    routes: list[str] | None = None,
    speed: float = 1.0,
) -> str:
    response = client.post(
        "/api/v1/replay/sessions",
        json={
            "dataset": "frozen_raw",
            "start_date": start_date,
            "end_date": end_date,
            "routes": routes if routes is not None else ["1", "79"],
            "metric": "avg_daily_rides",
            "speed": speed,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["session_id"]


def _control(client: TestClient, session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/replay/sessions/{session_id}/control", json=payload
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_openapi_exposes_replay_endpoints(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    replay_paths = {path for path in schema["paths"] if "/replay/" in path}

    assert replay_paths == REPLAY_PATHS


def test_session_creation_and_retrieval(client: TestClient) -> None:
    created = client.post(
        "/api/v1/replay/sessions",
        json={
            "dataset": "frozen_raw",
            "start_date": "2024-08-01",
            "end_date": "2024-08-14",
            "routes": ["1", "79"],
            "metric": "avg_daily_rides",
            "speed": 2.0,
        },
    )
    assert created.status_code == 200, created.text
    state = created.json()
    session_id = state["session_id"]

    retrieved = client.get(f"/api/v1/replay/sessions/{session_id}")

    assert retrieved.status_code == 200, retrieved.text
    fetched = retrieved.json()
    assert state["status"] == "idle"
    assert state["position"] == 0
    assert state["current_date"] == "2024-08-01"
    assert state["timeline_length"] == 14
    assert state["window"] == {"start": "2024-08-01", "end": "2024-08-14"}
    assert state["routes"] == ["1", "79"]
    assert state["speed"] == 2.0
    assert fetched["session_id"] == session_id
    assert fetched["status"] == state["status"]
    assert fetched["position"] == state["position"]
    assert len(state["meta"]["source_hash"]) == 64
    assert state["meta"]["dataset"] == "frozen_raw"
    assert state["meta"]["frozen"] is True
    assert any("daily ridership is never labelled hourly" in item for item in state["limitations"])


def test_single_date_request_sets_one_day_window(client: TestClient) -> None:
    response = client.post(
        "/api/v1/replay/sessions",
        json={"date": "2024-08-02", "routes": ["79"]},
    )

    assert response.status_code == 200, response.text
    state = response.json()
    assert state["window"] == {"start": "2024-08-02", "end": "2024-08-02"}
    assert state["timeline_length"] == 1
    assert state["current_date"] == "2024-08-02"


def test_controls_start_pause_resume_seek_speed_advance_reset(client: TestClient) -> None:
    session_id = _create(client, speed=2.0)

    state = _control(client, session_id, {"action": "start"})
    assert state["status"] == "playing"

    state = _control(client, session_id, {"action": "advance", "steps": 2})
    assert state["position"] == 4
    assert state["current_date"] == "2024-08-05"
    assert state["status"] == "playing"

    state = _control(client, session_id, {"action": "pause"})
    assert state["status"] == "paused"

    state = _control(client, session_id, {"action": "resume"})
    assert state["status"] == "playing"

    state = _control(client, session_id, {"action": "seek", "date": "2024-08-14"})
    assert state["position"] == 13
    assert state["current_date"] == "2024-08-14"

    state = _control(client, session_id, {"action": "speed", "speed": 0.5})
    assert state["speed"] == 0.5

    state = _control(client, session_id, {"action": "advance"})
    assert state["position"] == 13
    assert state["status"] == "completed"

    state = _control(client, session_id, {"action": "reset"})
    assert state["status"] == "idle"
    assert state["position"] == 0
    assert state["current_date"] == "2024-08-01"


def test_invalid_control_fields_and_state_transitions(client: TestClient) -> None:
    session_id = _create(client)

    invalid_speed = client.post(
        f"/api/v1/replay/sessions/{session_id}/control",
        json={"action": "speed", "speed": 1.5},
    )
    assert invalid_speed.status_code == 422
    assert invalid_speed.json()["code"] == "validation_error"

    missing_speed = client.post(
        f"/api/v1/replay/sessions/{session_id}/control", json={"action": "speed"}
    )
    assert missing_speed.status_code == 422

    extra_field = client.post(
        f"/api/v1/replay/sessions/{session_id}/control",
        json={"action": "pause", "speed": 1.0},
    )
    assert extra_field.status_code == 422

    early_pause = client.post(
        f"/api/v1/replay/sessions/{session_id}/control", json={"action": "pause"}
    )
    assert early_pause.status_code == 422
    assert early_pause.json()["code"] == "validation_error"

    early_advance = client.post(
        f"/api/v1/replay/sessions/{session_id}/control", json={"action": "advance"}
    )
    assert early_advance.status_code == 422


def test_invalid_ranges_and_dates_return_422(client: TestClient) -> None:
    both_date_and_window = client.post(
        "/api/v1/replay/sessions",
        json={"date": "2024-08-01", "start_date": "2024-08-01"},
    )
    inverted = client.post(
        "/api/v1/replay/sessions",
        json={"start_date": "2024-08-14", "end_date": "2024-08-01"},
    )
    outside_frozen = client.post(
        "/api/v1/replay/sessions", json={"date": "2024-07-31"}
    )

    for response in (both_date_and_window, inverted, outside_frozen):
        assert response.status_code == 422
        assert response.json()["code"] == "validation_error"

    session_id = _create(client, start_date="2024-08-01", end_date="2024-08-02")
    outside_seek = client.post(
        f"/api/v1/replay/sessions/{session_id}/control",
        json={"action": "seek", "date": "2024-08-03"},
    )
    assert outside_seek.status_code == 422

    outside_data = client.get(
        f"/api/v1/replay/sessions/{session_id}/data",
        params={"selected_date": "2024-08-03"},
    )
    assert outside_data.status_code == 422


def test_route_filtered_frame_uses_real_daily_rides(client: TestClient) -> None:
    session_id = _create(
        client, start_date="2024-08-01", end_date="2024-08-02", routes=["79"]
    )

    first = client.get(
        f"/api/v1/replay/sessions/{session_id}/data",
        params={"selected_date": "2024-08-01"},
    )
    assert first.status_code == 200, first.text
    payload = first.json()
    assert payload["date"] == "2024-08-01"
    assert payload["missing_date"] is False
    assert payload["routes"] == [
        {
            "route": "79",
            "rides": 15493,
            "avg_daily_rides": 15493.0,
            "observed": True,
            "reason": None,
        }
    ]
    assert payload["network"]["network_total_rides"] == 21626
    assert payload["meta"]["row_count"] == 1

    second = client.get(
        f"/api/v1/replay/sessions/{session_id}/data",
        params={"selected_date": "2024-08-02"},
    )
    assert second.status_code == 200
    assert second.json()["routes"][0]["rides"] == 15326
    assert second.json()["network"]["network_total_rides"] == 20608


def test_absent_route_on_observed_date_is_null_not_zero(client: TestClient) -> None:
    session_id = _create(
        client, start_date="2024-08-01", end_date="2024-08-03", routes=["1"]
    )

    response = client.get(
        f"/api/v1/replay/sessions/{session_id}/data",
        params={"selected_date": "2024-08-03"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["missing_date"] is False
    assert payload["network"] is not None
    assert payload["missing_routes"] == ["1"]
    assert payload["routes"][0]["rides"] is None
    assert payload["routes"][0]["observed"] is False
    assert payload["routes"][0]["reason"] == "no_observation_on_date"


def test_missing_network_date_has_no_invented_counts(client: TestClient) -> None:
    session_id = _create(
        client,
        start_date="2024-08-14",
        end_date="2024-08-15",
        routes=["1", "79"],
    )

    response = client.get(
        f"/api/v1/replay/sessions/{session_id}/data",
        params={"selected_date": "2024-08-15"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["missing_date"] is True
    assert payload["network"] is None
    assert payload["missing_routes"] == ["1", "79"]
    assert all(item["rides"] is None for item in payload["routes"])
    assert payload["meta"]["row_count"] == 0


def test_statistics_report_route_and_network_values_and_missing_dates(
    client: TestClient,
) -> None:
    session_id = _create(client, routes=["1"])

    response = client.get(f"/api/v1/replay/sessions/{session_id}/statistics")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["session_id"] == session_id
    assert payload["window"] == {"start": "2024-08-01", "end": "2024-08-14"}
    route_stats = payload["routes"]["routes"]
    assert len(route_stats) == 1
    assert route_stats[0]["route"] == "1"
    assert route_stats[0]["total_rides"] == 9739
    assert route_stats[0]["observed_days"] == 10
    assert payload["network"]["network_total_rides"] > 9739
    assert payload["missing_dates"] == [
        "2024-08-03",
        "2024-08-04",
        "2024-08-10",
        "2024-08-11",
    ]
    assert len(payload["network"]["meta"]["source_hash"]) == 64


def test_period_comparison_reuses_phase_three_alignment(client: TestClient) -> None:
    response = client.post(
        "/api/v1/replay/compare",
        json={
            "dataset": "frozen_raw",
            "routes": ["1", "79"],
            "current_start_date": "2024-08-08",
            "current_end_date": "2024-08-14",
            "baseline_start_date": "2024-08-01",
            "baseline_end_date": "2024-08-07",
            "metric": "avg_daily_rides",
            "granularity": "day",
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["routes"]["current_window"] == {
        "start": "2024-08-08",
        "end": "2024-08-14",
    }
    assert payload["routes"]["baseline_window"] == {
        "start": "2024-08-01",
        "end": "2024-08-07",
    }
    assert "2024-08-10" in payload["routes"]["missing_dates"]
    route79 = next(
        item for item in payload["routes"]["growth"] if item["route"] == "79"
    )
    assert route79["direction"] == "decline"
    assert payload["network_current"]["network_total_rides"] > 0
    assert payload["network_baseline"]["network_total_rides"] > 0
    assert len(payload["network_current"]["meta"]["source_hash"]) == 64


def test_comparison_requires_baseline_window(client: TestClient) -> None:
    response = client.post(
        "/api/v1/replay/compare",
        json={
            "routes": ["1"],
            "current_start_date": "2024-08-08",
            "current_end_date": "2024-08-14",
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_empty_dataset_reports_missing_dates_without_zero_fill(tmp_path: Path) -> None:
    with _client(build_analytics_settings(tmp_path, raw_rows=())) as test_client:
        session_id = _create(
            test_client,
            start_date="2024-08-01",
            end_date="2024-08-03",
            routes=["1"],
        )
        frame = test_client.get(
            f"/api/v1/replay/sessions/{session_id}/data",
            params={"selected_date": "2024-08-02"},
        )
        stats = test_client.get(f"/api/v1/replay/sessions/{session_id}/statistics")

    assert frame.status_code == 200, frame.text
    payload = frame.json()
    assert payload["missing_date"] is True
    assert payload["network"] is None
    assert all(item["rides"] is None for item in payload["routes"])

    assert stats.status_code == 200, stats.text
    summary = stats.json()
    assert summary["routes"]["routes"] == []
    assert summary["network"]["network_total_rides"] == 0
    assert summary["network"]["route_count"] == 0
    assert summary["missing_dates"] == [
        "2024-08-01",
        "2024-08-02",
        "2024-08-03",
    ]


def test_unknown_session_returns_structured_404(client: TestClient) -> None:
    response = client.get("/api/v1/replay/sessions/does-not-exist")

    assert response.status_code == 404
    assert response.json()["code"] == "replay_session_not_found"


def test_replay_responses_contain_no_tracker_telemetry(client: TestClient) -> None:
    session_id = _create(client)
    texts = [
        client.get(f"/api/v1/replay/sessions/{session_id}").text,
        client.get(f"/api/v1/replay/sessions/{session_id}/data").text,
        client.get(f"/api/v1/replay/sessions/{session_id}/statistics").text,
    ]

    for text in texts:
        lowered = text.lower()
        for forbidden in ("vehicle_id", "latitude", "longitude", "cta_bus_tracker"):
            assert forbidden not in lowered
