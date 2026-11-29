"""HTTP tests for /api/v1/live-analytics/* using controlled fakes."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.tracker import get_bus_tracker_service
from app.services.cta_bus_tracker import (
    TrackerAuthError,
    TrackerConfigurationError,
    TrackerResponseError,
    TrackerTimeoutError,
)

from live_analytics_fixtures import (
    FakeTrackerService,
    predictions_snapshot,
    prediction,
    snapshot,
    unknown_vehicle,
    vehicle,
    vehicles_snapshot,
)

ENVELOPE_FIELDS = {
    "source",
    "status",
    "fetched_at",
    "source_timestamp",
    "freshness",
    "served_from_cache",
    "cache_age_seconds",
    "is_live",
}
FRESHNESS_FIELDS = {"status", "age_seconds", "threshold_seconds"}


def configure(app: FastAPI, tracker: FakeTrackerService) -> None:
    app.dependency_overrides[get_bus_tracker_service] = lambda: tracker


def assert_envelope(payload: dict[str, Any]) -> None:
    assert set(payload["meta"]) == ENVELOPE_FIELDS
    assert payload["meta"]["source"] == "cta_bus_tracker_v3"
    assert set(payload["meta"]["freshness"]) == FRESHNESS_FIELDS
    assert payload["limitations"]


def by_route(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["route"]: item for item in payload["routes"]}


def test_all_live_analytics_endpoints_are_registered(app: FastAPI) -> None:
    paths = set(app.openapi()["paths"])

    assert {
        "/api/v1/live-analytics/overview",
        "/api/v1/live-analytics/routes",
        "/api/v1/live-analytics/vehicles/distribution",
        "/api/v1/live-analytics/predictions",
        "/api/v1/live-analytics/status",
        "/api/v1/live-analytics/best-route",
    } <= paths
    assert len([path for path in paths if "/live-analytics/" in path]) == 6


def test_overview_groups_routes_counts_active_delayed_and_predictions(
    app: FastAPI, client: TestClient
) -> None:
    tracker = FakeTrackerService(
        vehicles=vehicles_snapshot(), predictions=predictions_snapshot()
    )
    configure(app, tracker)

    response = client.get(
        "/api/v1/live-analytics/overview",
        params={
            "route": ["1", "X9"],
            "stop_id": ["123", "456"],
            "top": 5,
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert_envelope(payload)
    assert tracker.calls == [
        ("get_vehicles", (("1", "X9"),)),
        ("get_predictions", (("123", "456"), ("1", "X9"), 5)),
    ]
    assert payload["totals"] == {
        "requested_route_count": 2,
        "observed_route_count": 2,
        "vehicle_count": 3,
        "active_vehicle_count": 2,
        "delayed_vehicle_count": 2,
        "fresh_location_count": 2,
        "stale_location_count": 1,
        "unknown_location_count": 0,
    }
    route_1 = by_route(payload)["1"]
    assert route_1["status"] == "stale"
    assert route_1["active_vehicle_count"] == 1
    assert route_1["delayed_vehicle_count"] == 1
    assert by_route(payload)["X9"]["status"] == "live"
    assert payload["prediction_summary"]["prediction_count"] == 4
    assert payload["prediction_summary"]["arrival_prediction_count"] == 3
    assert payload["meta"]["is_live"] is False


def test_route_analytics_reports_no_vehicles_for_requested_route(
    app: FastAPI, client: TestClient
) -> None:
    configure(
        app,
        FakeTrackerService(vehicles=snapshot((), status="empty")),
    )

    response = client.get("/api/v1/live-analytics/routes", params={"route": "999"})

    assert response.status_code == 200
    payload = response.json()
    assert_envelope(payload)
    assert payload["totals"]["observed_route_count"] == 0
    assert payload["routes"][0]["status"] == "no_vehicles"
    assert payload["routes"][0]["vehicle_count"] == 0
    assert payload["routes"][0]["destination_counts"] == []


def test_empty_vehicle_response_is_not_live(app: FastAPI, client: TestClient) -> None:
    configure(app, FakeTrackerService(vehicles=snapshot((), status="empty")))

    response = client.get("/api/v1/live-analytics/routes", params={"route": "1"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["meta"]["status"] == "empty"
    assert payload["meta"]["is_live"] is False
    assert payload["meta"]["freshness"]["status"] == "unknown"
    assert payload["totals"]["vehicle_count"] == 0
    assert payload["routes"][0]["status"] == "no_vehicles"


def test_missing_and_stale_timestamps_are_never_live(
    app: FastAPI, client: TestClient
) -> None:
    configure(
        app,
        FakeTrackerService(
            vehicles=snapshot((unknown_vehicle(), vehicle("1002", "1", fresh=False)))
        ),
    )

    response = client.get("/api/v1/live-analytics/routes", params={"route": "1"})

    assert response.status_code == 200
    payload = response.json()
    summary = payload["routes"][0]
    assert summary["status"] == "stale"
    assert summary["active_vehicle_count"] == 0
    assert summary["unknown_location_count"] == 1
    assert summary["stale_location_count"] == 1
    assert summary["latest_source_timestamp"] is not None
    assert payload["meta"]["is_live"] is False


def test_distribution_returns_geo_points_and_bounded_limit(
    app: FastAPI, client: TestClient
) -> None:
    configure(app, FakeTrackerService(vehicles=vehicles_snapshot()))

    response = client.get(
        "/api/v1/live-analytics/vehicles/distribution",
        params={"route": ["1", "X9"], "limit": 2},
    )

    assert response.status_code == 200
    payload = response.json()
    assert_envelope(payload)
    assert payload["vehicle_count"] == 3
    assert payload["vehicle_limit"] == 2
    assert payload["vehicles_truncated"] is True
    assert len(payload["vehicles"]) == 2
    assert [item["vehicle_id"] for item in payload["vehicles"]] == ["1001", "1002"]
    assert set(payload["vehicles"][0]) == {
        "vehicle_id",
        "route",
        "destination",
        "latitude",
        "longitude",
        "heading",
        "pattern_id",
        "source_timestamp",
        "location_status",
        "location_age_seconds",
        "is_live",
        "delayed",
        "speed_mph",
        "passenger_load",
        "zone",
    }
    shares = {item["route"]: item["share_active_pct"] for item in payload["routes"]}
    assert shares == {"1": 50.0, "X9": 50.0}


def test_prediction_aggregation_uses_only_documented_cta_fields(
    app: FastAPI, client: TestClient
) -> None:
    tracker = FakeTrackerService(predictions=predictions_snapshot())
    configure(app, tracker)

    response = client.get(
        "/api/v1/live-analytics/predictions",
        params={
            "stop_id": ["123", "456"],
            "route": ["1", "X9"],
            "top": 5,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert_envelope(payload)
    assert tracker.calls == [
        ("get_predictions", (("123", "456"), ("1", "X9"), 5))
    ]
    assert payload["summary"] == {
        "requested_stop_count": 2,
        "requested_route_count": 2,
        "prediction_count": 4,
        "arrival_prediction_count": 3,
        "departure_prediction_count": 1,
        "delayed_prediction_count": 1,
        "canceled_prediction_count": 1,
        "fresh_prediction_count": 3,
        "stale_prediction_count": 1,
        "next_arrival_minutes": 3.0,
    }
    group_1, group_x9 = payload["groups"]
    assert (group_1["stop_id"], group_1["route"]) == ("123", "1")
    assert group_1["next_arrival_minutes"] == 3.0
    assert group_1["canceled_prediction_count"] == 1
    assert group_1["directions"][0]["direction"] == "Eastbound"
    assert group_x9["next_arrival_minutes"] is None
    assert len(payload["predictions"]) == 4
    assert payload["predictions"][0]["prediction_type"] in {"A", "D"}


def test_feed_status_reports_live_when_all_requested_feeds_are_fresh(
    app: FastAPI, client: TestClient
) -> None:
    tracker = FakeTrackerService(
        vehicles=snapshot((vehicle("1001", "1"),)),
        predictions=snapshot((prediction("123", "1", "Eastbound", "A", minutes=4.0),)),
    )
    configure(app, tracker)

    response = client.get(
        "/api/v1/live-analytics/status",
        params={"route": "1", "stop_id": "123"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["overall_status"] == "live"
    assert payload["live"] is True
    assert [check["feed"] for check in payload["checks"]] == ["vehicles", "predictions"]
    assert all(check["live_status"] == "live" for check in payload["checks"])
    assert tracker.calls[1] == ("get_predictions", (("123",), (), None))


def test_feed_status_reports_partial_when_one_feed_is_stale(
    app: FastAPI, client: TestClient
) -> None:
    configure(
        app,
        FakeTrackerService(
            vehicles=snapshot((vehicle("1002", "1", fresh=False),)),
            predictions=snapshot((prediction("123", "1", "Eastbound", "A", minutes=4.0),)),
        ),
    )

    response = client.get(
        "/api/v1/live-analytics/status",
        params={"route": "1", "stop_id": "123"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["overall_status"] == "partial"
    assert payload["live"] is False
    vehicle_check, prediction_check = payload["checks"]
    assert vehicle_check["live_status"] == "stale"
    assert vehicle_check["is_live"] is False
    assert "threshold" in vehicle_check["reason"]
    assert prediction_check["live_status"] == "live"


def test_feed_status_reports_empty_without_claiming_live(
    app: FastAPI, client: TestClient
) -> None:
    configure(
        app,
        FakeTrackerService(
            vehicles=snapshot((), status="empty"),
            predictions=snapshot((), status="empty"),
        ),
    )

    response = client.get(
        "/api/v1/live-analytics/status",
        params={"route": "1", "stop_id": "123"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["overall_status"] == "empty"
    assert payload["live"] is False
    assert all(check["live_status"] == "empty" for check in payload["checks"])


def test_best_route_ranks_live_vehicle_evidence_only(
    app: FastAPI, client: TestClient
) -> None:
    configure(
        app,
        FakeTrackerService(
            vehicles=snapshot(
                (
                    vehicle("1001", "1"),
                    vehicle("1002", "1", fresh=False, delayed=True),
                    vehicle("1004", "X9", delayed=True),
                )
            )
        ),
    )

    response = client.get(
        "/api/v1/live-analytics/best-route",
        params={"route": ["1", "X9", "999"], "min_fresh_vehicles": 1},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert_envelope(payload)
    assert payload["ranking_method"] == "deterministic_live_vehicle_evidence_rank_v1"
    assert payload["leading_route"] == "1"
    assert "not an operational recommendation" in payload["criteria"][-1]
    assert any(
        "normalized from America/Chicago local time to UTC" in item
        for item in payload["limitations"]
    )
    entries = {item["route"]: item for item in payload["ranked_routes"]}
    assert entries["1"]["rank"] == 1
    assert entries["1"]["fresh_location_count"] == 1
    assert entries["X9"]["rank"] == 2
    assert entries["999"]["rank"] is None
    assert entries["999"]["evidence_status"] == "no_vehicles"


def test_best_route_marks_insufficient_evidence_without_leading_route(
    app: FastAPI, client: TestClient
) -> None:
    configure(
        app,
        FakeTrackerService(
            vehicles=snapshot((vehicle("1001", "1"), vehicle("1004", "X9")))
        ),
    )

    response = client.get(
        "/api/v1/live-analytics/best-route",
        params={"route": ["1", "X9"], "min_fresh_vehicles": 2},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["leading_route"] is None
    assert "No requested route met" in payload["leading_route_reason"]
    assert all(item["rank"] is None for item in payload["ranked_routes"])
    assert all(item["evidence_status"] == "insufficient" for item in payload["ranked_routes"])


def test_best_route_tied_evidence_reports_tie_and_shared_rank(
    app: FastAPI, client: TestClient
) -> None:
    configure(
        app,
        FakeTrackerService(
            vehicles=snapshot((vehicle("1001", "1"), vehicle("1004", "X9")))
        ),
    )

    response = client.get(
        "/api/v1/live-analytics/best-route",
        params={"route": ["1", "X9"]},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["leading_route"] is None
    assert "tied" in payload["leading_route_reason"]
    assert [item["rank"] for item in payload["ranked_routes"]] == [1, 1]


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/live-analytics/overview",
        "/api/v1/live-analytics/overview?route=bad-route",
        "/api/v1/live-analytics/routes?route=" + ",".join(str(i) for i in range(11)),
        "/api/v1/live-analytics/vehicles/distribution?route=1&limit=0",
        "/api/v1/live-analytics/vehicles/distribution?route=1&limit=1001",
        "/api/v1/live-analytics/predictions",
        "/api/v1/live-analytics/predictions?stop_id=abc",
        "/api/v1/live-analytics/predictions?stop_id=123&top=51",
        "/api/v1/live-analytics/status",
        "/api/v1/live-analytics/status?stop_id=abc",
        "/api/v1/live-analytics/best-route",
        "/api/v1/live-analytics/best-route?route=1&min_fresh_vehicles=0",
    ],
)
def test_invalid_queries_return_structured_validation_error(
    app: FastAPI, client: TestClient, path: str
) -> None:
    configure(app, FakeTrackerService())

    response = client.get(path)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (TrackerAuthError("auth failed"), 401, "cta_authentication_failed"),
        (TrackerConfigurationError("no key"), 503, "tracker_not_configured"),
        (TrackerResponseError("bad payload"), 502, "cta_invalid_response"),
        (TrackerTimeoutError("timed out"), 504, "cta_upstream_timeout"),
    ],
)
def test_upstream_errors_use_existing_tracker_error_envelope(
    app: FastAPI,
    client: TestClient,
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    configure(app, FakeTrackerService(vehicle_error=error))

    response = client.get("/api/v1/live-analytics/routes", params={"route": "1"})

    assert response.status_code == status_code
    assert response.json()["code"] == code
