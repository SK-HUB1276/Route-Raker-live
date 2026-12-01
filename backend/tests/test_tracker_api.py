"""API tests for /api/v1/tracker/* using controlled fakes."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import tracker as tracker_module
from app.api.v1.tracker import get_bus_tracker_service
from app.core.config import get_settings
from app.services.cta_bus_tracker import (
    CtaBusTrackerService,
    TrackerAuthError,
    TrackerConfigurationError,
    TrackerDirection,
    TrackerNotFoundError,
    TrackerPrediction,
    TrackerRateLimitError,
    TrackerResponseError,
    TrackerRoute,
    TrackerSnapshot,
    TrackerStop,
    TrackerTimeoutError,
    TrackerUnavailableError,
    TrackerValidationError,
    TrackerVehicle,
)

TEST_KEY = "1234567890123456789012345"
FETCHED_AT = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
SOURCE_TIMESTAMP = datetime(2026, 11, 27, 11, 59, 30, tzinfo=timezone.utc)
STALE_TIMESTAMP = datetime(2026, 11, 27, 11, 50, tzinfo=timezone.utc)


class FakeTrackerService:
    """Record calls and return prepared snapshots or errors."""

    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def _return(self, name: str, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((name, args, kwargs))
        if self.error is not None:
            raise self.error
        return self.result

    def get_routes(self) -> Any:
        return self._return("get_routes")

    def get_vehicles(self, routes: Any) -> Any:
        return self._return("get_vehicles", routes)

    def get_directions(self, route: str) -> Any:
        return self._return("get_directions", route)

    def get_stops(self, route: str, direction: str) -> Any:
        return self._return("get_stops", route, direction)

    def get_stops_by_ids(self, stop_ids: Any) -> Any:
        return self._return("get_stops_by_ids", stop_ids)

    def get_predictions(self, stop_ids: Any, routes: Any, top: Any) -> Any:
        return self._return("get_predictions", stop_ids, routes, top)


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self._status_code = status_code

    def raise_for_status(self) -> None:
        if self._status_code >= 400:
            request = httpx.Request("GET", "https://www.ctabustracker.com/bustime/api/v3/getroutes")
            response = httpx.Response(self._status_code, request=request, json={"error": "upstream"})
            raise httpx.HTTPStatusError("upstream error", request=request, response=response)

    def json(self) -> Any:
        return self._payload


class FakeClient:
    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.params: dict[str, Any] = {}

    def get(self, url: str, *, params: Any, timeout: Any) -> FakeResponse:
        self.params = dict(params)
        return FakeResponse(self.payload)


def make_snapshot(
    items: tuple[Any, ...],
    *,
    status: str = "ok",
    freshness_status: str = "fresh",
    is_live: bool | None = None,
) -> TrackerSnapshot[Any]:
    if is_live is None:
        is_live = False
        if status == "ok" and freshness_status == "fresh" and items:
            if all(hasattr(item, "is_live") for item in items):
                is_live = all(bool(item.is_live) for item in items)
            elif all(hasattr(item, "status") for item in items):
                is_live = all(item.status == "fresh" for item in items)
    return TrackerSnapshot(
        source="cta_bus_tracker_v3",
        status=status,  # type: ignore[arg-type]
        fetched_at=FETCHED_AT,
        source_timestamp=SOURCE_TIMESTAMP if items else None,
        freshness_status=freshness_status,  # type: ignore[arg-type]
        freshness_age_seconds=30 if items else None,
        freshness_threshold_seconds=120,
        served_from_cache=False,
        cache_age_seconds=0.0,
        is_live=is_live,
        items=items,
    )


def route_items() -> tuple[TrackerRoute, ...]:
    return (
        TrackerRoute(
            route="1", name="Indiana/Hyde Park", color="#000000", display_route="1"
        ),
    )


def direction_items() -> tuple[TrackerDirection, ...]:
    return (TrackerDirection(id="Eastbound", name="Eastbound"),)


def stop_items() -> tuple[TrackerStop, ...]:
    return (
        TrackerStop(
            stop_id="123",
            name="Michigan & Madison",
            latitude=41.882,
            longitude=-87.624,
            detour_added=(),
            detour_removed=("DT1",),
            ada=True,
        ),
    )


def vehicle_items() -> tuple[TrackerVehicle, ...]:
    return (
        TrackerVehicle(
            vehicle_id="1001",
            route="1",
            destination="Downtown",
            latitude=41.88,
            longitude=-87.62,
            heading=90,
            pattern_id=123,
            source_timestamp=SOURCE_TIMESTAMP,
            location_status="fresh",
            location_age_seconds=30,
            is_live=True,
            delayed=False,
            speed_mph=12,
            passenger_load="EMPTY",
            zone=None,
        ),
        TrackerVehicle(
            vehicle_id="1002",
            route="X9",
            destination="Downtown",
            latitude=41.87,
            longitude=-87.61,
            heading=None,
            pattern_id=None,
            source_timestamp=STALE_TIMESTAMP,
            location_status="stale",
            location_age_seconds=600,
            is_live=False,
            delayed=True,
            speed_mph=None,
            passenger_load=None,
            zone=None,
        ),
    )


def prediction_items() -> tuple[TrackerPrediction, ...]:
    return (
        TrackerPrediction(
            stop_id="123",
            stop_name="Michigan & Madison",
            vehicle_id="1001",
            route="1",
            direction="Eastbound",
            destination="Downtown",
            prediction_type="A",
            predicted_timestamp=SOURCE_TIMESTAMP,
            generated_timestamp=SOURCE_TIMESTAMP,
            minutes=5.0,
            delayed=False,
            dynamic_action=18,
            is_canceled=True,
            status="fresh",
            age_seconds=30,
            passenger_load="EMPTY",
        ),
    )


def configure(app: FastAPI, service: FakeTrackerService | CtaBusTrackerService) -> None:
    app.dependency_overrides[get_bus_tracker_service] = lambda: service


def make_real_service(payload: Any) -> tuple[CtaBusTrackerService, FakeClient]:
    settings = replace(
        get_settings(),
        cta_bus_tracker_api_key=TEST_KEY,
        cta_tracker_min_request_interval_seconds=0.0,
    )
    client = FakeClient(payload)
    return CtaBusTrackerService(settings, client=client), client


def test_all_tracker_routes_are_registered(app: FastAPI) -> None:
    paths = set(app.openapi()["paths"])
    assert {
        "/api/v1/tracker/routes",
        "/api/v1/tracker/vehicles",
        "/api/v1/tracker/directions",
        "/api/v1/tracker/stops",
        "/api/v1/tracker/predictions",
    } <= paths


def test_cors_preflight_allows_frontend_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/tracker/vehicles",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "GET" in response.headers["access-control-allow-methods"]


def test_missing_configuration_returns_actionable_code(
    app: FastAPI, client: TestClient
) -> None:
    configure(app, FakeTrackerService(error=TrackerConfigurationError("no key")))

    response = client.get("/api/v1/tracker/routes")

    assert response.status_code == 503
    payload = response.json()
    assert payload["code"] == "tracker_not_configured"
    assert "backend service shell" in payload["detail"]


def test_routes_endpoint_success(
    app: FastAPI, client: TestClient
) -> None:
    service = FakeTrackerService(make_snapshot(route_items()))
    configure(app, service)

    response = client.get("/api/v1/tracker/routes")

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "source",
        "status",
        "fetched_at",
        "source_timestamp",
        "freshness",
        "served_from_cache",
        "cache_age_seconds",
        "is_live",
        "routes",
        "route_count",
    }
    assert payload["source"] == "cta_bus_tracker_v3"
    assert payload["is_live"] is False
    assert payload["route_count"] == 1
    assert payload["routes"][0]["route"] == "1"
    assert payload["served_from_cache"] is False
    assert service.calls[0][0] == "get_routes"


def test_vehicles_endpoint_preserves_stale_flag(
    app: FastAPI, client: TestClient
) -> None:
    service = FakeTrackerService(make_snapshot(vehicle_items()))
    configure(app, service)

    response = client.get("/api/v1/tracker/vehicles?route=1&route=X9")

    assert response.status_code == 200
    payload = response.json()
    assert payload["vehicle_count"] == 2
    assert service.calls[0][1] == (("1", "X9"),)
    fresh, stale = payload["vehicles"]
    assert fresh["location_status"] == "fresh"
    assert fresh["is_live"] is True
    assert stale["location_status"] == "stale"
    assert stale["is_live"] is False
    assert stale["location_age_seconds"] == 600
    assert payload["is_live"] is False


def test_vehicles_endpoint_preserves_unknown_timestamp_as_not_live(
    app: FastAPI, client: TestClient
) -> None:
    unknown = replace(
        vehicle_items()[0],
        source_timestamp=None,
        location_status="unknown",
        location_age_seconds=None,
        is_live=False,
    )
    service = FakeTrackerService(
        make_snapshot((unknown,), freshness_status="unknown")
    )
    configure(app, service)

    response = client.get("/api/v1/tracker/vehicles?route=1")

    assert response.status_code == 200
    payload = response.json()
    vehicle = payload["vehicles"][0]
    assert vehicle["source_timestamp"] is None
    assert vehicle["location_status"] == "unknown"
    assert vehicle["location_age_seconds"] is None
    assert vehicle["is_live"] is False
    assert payload["freshness"]["status"] == "unknown"
    assert payload["is_live"] is False


def test_vehicles_endpoint_accepts_comma_separated_routes(
    app: FastAPI, client: TestClient
) -> None:
    service = FakeTrackerService(make_snapshot(vehicle_items()[:1]))
    configure(app, service)

    response = client.get("/api/v1/tracker/vehicles?route=1,X9")

    assert response.status_code == 200
    assert service.calls[0][1] == (("1", "X9"),)
    assert response.json()["is_live"] is True


def test_empty_vehicles_response(app: FastAPI, client: TestClient) -> None:
    service = FakeTrackerService(
        make_snapshot((), status="empty", freshness_status="unknown")
    )
    configure(app, service)

    response = client.get("/api/v1/tracker/vehicles?route=1")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "empty"
    assert payload["vehicles"] == []
    assert payload["vehicle_count"] == 0
    assert payload["source_timestamp"] is None
    assert payload["freshness"]["status"] == "unknown"
    assert payload["freshness"]["age_seconds"] is None
    assert payload["is_live"] is False


def test_directions_endpoint_success(app: FastAPI, client: TestClient) -> None:
    service = FakeTrackerService(make_snapshot(direction_items()))
    configure(app, service)

    response = client.get("/api/v1/tracker/directions?route=1")

    assert response.status_code == 200
    payload = response.json()
    assert payload["direction_count"] == 1
    assert payload["directions"][0]["id"] == "Eastbound"
    assert service.calls[0][1] == ("1",)


def test_stops_endpoint_by_route_direction(app: FastAPI, client: TestClient) -> None:
    service = FakeTrackerService(make_snapshot(stop_items()))
    configure(app, service)

    response = client.get("/api/v1/tracker/stops?route=1&direction=Eastbound")

    assert response.status_code == 200
    payload = response.json()
    assert payload["stop_count"] == 1
    assert payload["stops"][0]["stop_id"] == "123"
    assert service.calls[0][:2] == ("get_stops", ("1", "Eastbound"))


def test_stops_endpoint_by_ids(app: FastAPI, client: TestClient) -> None:
    service = FakeTrackerService(make_snapshot(stop_items()))
    configure(app, service)

    response = client.get("/api/v1/tracker/stops?stop_id=123&stop_id=456")

    assert response.status_code == 200
    assert service.calls[0][:2] == ("get_stops_by_ids", (("123", "456"),))


def test_predictions_endpoint_success(app: FastAPI, client: TestClient) -> None:
    service = FakeTrackerService(make_snapshot(prediction_items()))
    configure(app, service)

    response = client.get(
        "/api/v1/tracker/predictions?stop_id=123&route=1&top=5"
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["prediction_count"] == 1
    item = payload["predictions"][0]
    assert item["stop_id"] == "123"
    assert item["is_canceled"] is True
    assert item["status"] == "fresh"
    assert payload["is_live"] is True
    assert service.calls[0][1] == (
        ("123",),
        ("1",),
        5,
    )


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/tracker/vehicles",
        "/api/v1/tracker/vehicles?route=" + ",".join(str(i) for i in range(11)),
        "/api/v1/tracker/vehicles?route=bad-route",
        "/api/v1/tracker/directions?route=bad-route",
        "/api/v1/tracker/stops",
        "/api/v1/tracker/stops?route=1",
        "/api/v1/tracker/stops?route=1&direction=Eastbound&stop_id=123",
        "/api/v1/tracker/stops?stop_id=abc",
        "/api/v1/tracker/predictions",
        "/api/v1/tracker/predictions?stop_id=123&top=0",
        "/api/v1/tracker/predictions?stop_id=123&top=51",
    ],
)
def test_invalid_requests_return_validation_error(
    app: FastAPI, client: TestClient, path: str
) -> None:
    configure(app, FakeTrackerService(make_snapshot(vehicle_items())))

    response = client.get(path)

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (TrackerAuthError("auth failed"), 401, "cta_authentication_failed"),
        (TrackerRateLimitError("rate limited"), 429, "cta_rate_limited"),
        (TrackerNotFoundError("not found"), 404, "cta_no_data"),
        (TrackerValidationError("bad parameter"), 422, "validation_error"),
        (TrackerTimeoutError("timed out"), 504, "cta_upstream_timeout"),
        (TrackerResponseError("bad payload"), 502, "cta_invalid_response"),
        (TrackerUnavailableError("offline"), 502, "cta_upstream_error"),
        (TrackerConfigurationError("no key"), 503, "tracker_not_configured"),
    ],
)
def test_tracker_errors_are_mapped(
    app: FastAPI,
    client: TestClient,
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    configure(app, FakeTrackerService(error=error))

    response = client.get("/api/v1/tracker/vehicles?route=1")

    assert response.status_code == status_code
    assert response.json()["code"] == code


def test_auth_failure_does_not_leak_key(
    app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    payload = {
        "bustime-response": {
            "error": [{"msg": "Invalid API access key supplied"}]
        }
    }
    service, _ = make_real_service(payload)
    configure(app, service)

    with caplog.at_level(logging.DEBUG):
        logging.getLogger("httpx").info(
            "HTTP Request: GET %s",
            f"https://www.ctabustracker.com/bustime/api/v3/getroutes?key={TEST_KEY}&format=json",
        )
        response = client.get("/api/v1/tracker/routes")

    assert response.status_code == 401
    assert response.json()["code"] == "cta_authentication_failed"
    assert TEST_KEY not in response.text
    assert TEST_KEY not in caplog.text


def test_success_response_does_not_leak_key(
    app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    payload = {
        "bustime-response": {
            "routes": [
                {
                    "rt": "1",
                    "rtnm": "Indiana/Hyde Park",
                    "rtclr": "#000000",
                    "rtdd": "1",
                }
            ]
        }
    }
    service, fake_client = make_real_service(payload)
    configure(app, service)

    with caplog.at_level(logging.DEBUG):
        logging.getLogger("httpx").info(
            "HTTP Request: GET %s",
            f"https://www.ctabustracker.com/bustime/api/v3/getroutes?key={TEST_KEY}&format=json",
        )
        response = client.get("/api/v1/tracker/routes")

    assert response.status_code == 200
    assert fake_client.params["key"] == TEST_KEY
    assert TEST_KEY not in response.text
    assert TEST_KEY not in caplog.text
