"""Tests for the server-side CTA Bus Tracker v3 connector."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest

from app.core.config import get_settings
from app.services import cta_bus_tracker as tracker_module
from app.services.cta_bus_tracker import (
    CtaBusTrackerService,
    TrackerAuthError,
    TrackerConfigurationError,
    TrackerRateLimitError,
    TrackerResponseError,
    TrackerTimeoutError,
    TrackerValidationError,
)

TEST_KEY = "1234567890123456789012345"
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
FRESH_LOCAL = "20261127 05:59:30"
STALE_LOCAL = "20261126 06:00:00"
PREDICTED_LOCAL = "20261127 06:05:00"


def make_settings(**overrides: Any):
    values: dict[str, Any] = {
        "cta_bus_tracker_api_key": TEST_KEY,
        "cta_tracker_timeout_seconds": 5.0,
        "cta_tracker_retries": 0,
        "cta_tracker_retry_backoff_seconds": 0.0,
        "cta_tracker_min_request_interval_seconds": 0.0,
        "cta_tracker_realtime_cache_ttl_seconds": 15,
        "cta_tracker_reference_cache_ttl_seconds": 300,
        "cta_tracker_vehicle_stale_seconds": 120,
        "cta_tracker_prediction_stale_seconds": 120,
    }
    values.update(overrides)
    return replace(get_settings(), **values)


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
    def __init__(self, *responses: Any) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def get(self, url: str, *, params: Any, timeout: Any) -> FakeResponse:
        self.calls.append({"url": url, "params": dict(params), "timeout": timeout})
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, FakeResponse):
            return item
        return FakeResponse(item)


def routes_payload() -> dict[str, Any]:
    return {
        "bustime-response": {
            "routes": [
                {
                    "rt": "1",
                    "rtnm": "Indiana/Hyde Park",
                    "rtclr": "#000000",
                    "rtdd": "1",
                },
                {"rt": "X9", "rtnm": "Ashland Express", "rtclr": "#ffffff", "rtdd": "X9"},
            ]
        }
    }


def directions_payload() -> dict[str, Any]:
    return {
        "bustime-response": {
            "directions": [
                {"id": "Eastbound", "name": "Eastbound"},
                {"id": "Westbound", "name": "Westbound"},
            ]
        }
    }


def stops_payload() -> dict[str, Any]:
    return {
        "bustime-response": {
            "stops": [
                {
                    "stpid": "123",
                    "stpnm": "Michigan & Madison",
                    "lat": 41.882,
                    "lon": -87.624,
                    "dtrrem": ["DT1"],
                    "ada": "true",
                }
            ]
        }
    }


def vehicle_row(vehicle_id: str, route: str, tmstmp: str) -> dict[str, Any]:
    return {
        "vid": vehicle_id,
        "tmstmp": tmstmp,
        "lat": "41.88",
        "lon": "-87.62",
        "hdg": "90",
        "pid": "123",
        "rt": route,
        "des": "Downtown",
        "dly": "false",
        "spd": "12",
        "psgld": "EMPTY",
        "zone": "",
    }


def vehicles_payload() -> dict[str, Any]:
    return {
        "bustime-response": {
            "vehicle": [
                vehicle_row("1001", "1", FRESH_LOCAL),
                vehicle_row("1002", "X9", STALE_LOCAL),
            ]
        }
    }


def predictions_payload() -> dict[str, Any]:
    return {
        "bustime-response": {
            "prd": [
                {
                    "tmstmp": FRESH_LOCAL,
                    "typ": "A",
                    "stpid": "123",
                    "stpnm": "Michigan & Madison",
                    "vid": "1001",
                    "dstp": "1200",
                    "rt": "1",
                    "rtdd": "1",
                    "rtdir": "Eastbound",
                    "des": "Downtown",
                    "prdtm": PREDICTED_LOCAL,
                    "dly": "false",
                    "dyn": "18",
                    "prdctdn": "5",
                    "psgld": "EMPTY",
                }
            ]
        }
    }


def test_get_routes_normalizes_and_uses_cache() -> None:
    client = FakeClient(routes_payload())
    service = CtaBusTrackerService(make_settings(), client=client)

    first = service.get_routes(now=NOW)
    second = service.get_routes(now=NOW)

    assert [route.route for route in first.items] == ["1", "X9"]
    assert first.items[0].name == "Indiana/Hyde Park"
    assert first.status == "ok"
    assert first.source == "cta_bus_tracker_v3"
    assert first.source_timestamp is None
    assert first.freshness_status == "unknown"
    assert first.is_live is False
    assert second.served_from_cache is True
    assert len(client.calls) == 1
    assert client.calls[0]["url"].endswith("/getroutes")
    assert client.calls[0]["params"]["format"] == "json"
    assert client.calls[0]["params"]["key"] == TEST_KEY


def test_get_vehicles_filters_routes_and_flags_stale_locations() -> None:
    client = FakeClient(vehicles_payload())
    service = CtaBusTrackerService(make_settings(), client=client)

    snapshot = service.get_vehicles(["1", "X9"], now=NOW)

    assert client.calls[0]["params"]["rt"] == "1,X9"
    assert client.calls[0]["params"]["tmres"] == "s"
    assert len(snapshot.items) == 2
    assert all(vehicle.route in {"1", "X9"} for vehicle in snapshot.items)
    fresh, stale = snapshot.items
    assert fresh.is_live is True
    assert fresh.location_status == "fresh"
    assert fresh.location_age_seconds == 30
    assert stale.is_live is False
    assert stale.location_status == "stale"
    assert stale.location_age_seconds > 120
    assert all(vehicle.source_timestamp.tzinfo is not None for vehicle in snapshot.items)
    assert snapshot.freshness_status == "stale"
    assert snapshot.is_live is False


def test_missing_vehicle_timestamp_is_unknown_and_never_live() -> None:
    row = vehicle_row("1003", "1", FRESH_LOCAL)
    row["tmstmp"] = ""
    payload = {"bustime-response": {"vehicle": [row]}}
    client = FakeClient(payload)
    service = CtaBusTrackerService(make_settings(), client=client)

    snapshot = service.get_vehicles("1", now=NOW)

    vehicle = snapshot.items[0]
    assert vehicle.source_timestamp is None
    assert vehicle.location_status == "unknown"
    assert vehicle.location_age_seconds is None
    assert vehicle.is_live is False
    assert snapshot.freshness_status == "unknown"
    assert snapshot.is_live is False


def test_invalid_vehicle_coordinates_are_rejected() -> None:
    row = vehicle_row("1004", "1", FRESH_LOCAL)
    row["lat"] = "91"
    payload = {"bustime-response": {"vehicle": [row]}}
    client = FakeClient(payload)
    service = CtaBusTrackerService(make_settings(), client=client)

    with pytest.raises(TrackerResponseError, match="invalid vehicle data"):
        service.get_vehicles("1", now=NOW)

    assert service._cache == {}


def test_cached_vehicle_freshness_is_recomputed_at_serve_time() -> None:
    row = vehicle_row("1005", "1", "20261127 05:58:10")
    payload = {"bustime-response": {"vehicle": [row]}}
    client = FakeClient(payload)
    service = CtaBusTrackerService(make_settings(), client=client)

    first = service.get_vehicles("1", now=NOW)
    cached = service.get_vehicles("1", now=NOW.replace(second=15))

    assert first.items[0].location_status == "fresh"
    assert first.items[0].is_live is True
    assert first.is_live is True
    assert cached.served_from_cache is True
    assert cached.items[0].location_status == "stale"
    assert cached.items[0].location_age_seconds == 125
    assert cached.items[0].is_live is False
    assert cached.is_live is False
    assert cached.freshness_status == "stale"
    assert len(client.calls) == 1


def test_cached_prediction_freshness_is_recomputed_at_serve_time() -> None:
    client = FakeClient(predictions_payload())
    service = CtaBusTrackerService(
        make_settings(cta_tracker_realtime_cache_ttl_seconds=180), client=client
    )

    first = service.get_predictions("123", now=NOW)
    cached = service.get_predictions("123", now=NOW.replace(minute=1, second=31))

    assert first.items[0].status == "fresh"
    assert first.is_live is True
    assert cached.served_from_cache is True
    assert cached.items[0].status == "stale"
    assert cached.is_live is False
    assert len(client.calls) == 1


def test_empty_vehicle_list_is_valid() -> None:
    client = FakeClient({"bustime-response": {}})
    service = CtaBusTrackerService(make_settings(), client=client)

    snapshot = service.get_vehicles("1", now=NOW)

    assert snapshot.status == "empty"
    assert snapshot.items == ()
    assert snapshot.source_timestamp is None
    assert snapshot.freshness_status == "unknown"
    assert snapshot.is_live is False


def test_more_than_ten_routes_is_rejected_before_request() -> None:
    client = FakeClient()
    service = CtaBusTrackerService(make_settings(), client=client)
    routes = [str(number) for number in range(11)]

    with pytest.raises(TrackerValidationError, match="at most 10"):
        service.get_vehicles(routes, now=NOW)

    assert client.calls == []


def test_directions_and_stops_use_documented_parameters() -> None:
    client = FakeClient(directions_payload(), stops_payload())
    service = CtaBusTrackerService(make_settings(), client=client)

    directions = service.get_directions("1", now=NOW)
    stops = service.get_stops_by_ids("123", now=NOW)

    assert [item.id for item in directions.items] == ["Eastbound", "Westbound"]
    assert client.calls[0]["params"]["rt"] == "1"
    assert client.calls[1]["url"].endswith("/getstops")
    assert client.calls[1]["params"]["stpid"] == "123"
    assert stops.items[0].stop_id == "123"
    assert stops.items[0].detour_removed == ("DT1",)
    assert stops.items[0].ada is True


def test_route_and_direction_stops_call_uses_rt_and_dir() -> None:
    client = FakeClient(stops_payload())
    service = CtaBusTrackerService(make_settings(), client=client)

    service.get_stops("1", "Eastbound", now=NOW)

    assert client.calls[0]["params"]["rt"] == "1"
    assert client.calls[0]["params"]["dir"] == "Eastbound"


def test_predictions_are_normalized_and_filtered_by_route() -> None:
    client = FakeClient(predictions_payload())
    service = CtaBusTrackerService(make_settings(), client=client)

    snapshot = service.get_predictions("123", ["1"], top=5, now=NOW)

    assert client.calls[0]["params"]["stpid"] == "123"
    assert client.calls[0]["params"]["rt"] == "1"
    assert client.calls[0]["params"]["top"] == "5"
    prediction = snapshot.items[0]
    assert prediction.prediction_type == "A"
    assert prediction.route == "1"
    assert prediction.is_canceled is True
    assert prediction.status == "fresh"
    assert prediction.generated_timestamp.tzinfo is not None
    assert snapshot.source_timestamp is not None
    assert snapshot.is_live is True


def test_due_prediction_countdown_is_zero_minutes() -> None:
    payload = predictions_payload()
    payload["bustime-response"]["prd"][0]["prdctdn"] = "DUE"
    client = FakeClient(payload)
    service = CtaBusTrackerService(make_settings(), client=client)

    snapshot = service.get_predictions("123", now=NOW)

    assert snapshot.items[0].minutes == 0.0
    assert snapshot.is_live is True


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"wrong": {}},
        {"bustime-response": {"routes": "bad"}},
        {"bustime-response": {"routes": [{"rtnm": "Missing route id"}]}},
    ],
)
def test_malformed_responses_are_rejected(payload: Any) -> None:
    client = FakeClient(payload)
    service = CtaBusTrackerService(make_settings(), client=client)

    with pytest.raises(TrackerResponseError):
        service.get_routes(now=NOW)


def test_auth_failure_does_not_echo_key() -> None:
    payload = {
        "bustime-response": {"error": [{"msg": "Invalid API access key supplied"}]}
    }
    client = FakeClient(payload)
    service = CtaBusTrackerService(make_settings(), client=client)

    with pytest.raises(TrackerAuthError) as exc_info:
        service.get_routes(now=NOW)

    assert TEST_KEY not in str(exc_info.value)


def test_timeout_raises_tracker_timeout_error() -> None:
    request = httpx.Request("GET", "https://www.ctabustracker.com/bustime/api/v3/getroutes")
    client = FakeClient(httpx.ReadTimeout("slow", request=request))
    service = CtaBusTrackerService(make_settings(), client=client)

    with pytest.raises(TrackerTimeoutError):
        service.get_routes(now=NOW)


def test_transient_timeout_is_retried_once() -> None:
    request = httpx.Request("GET", "https://www.ctabustracker.com/bustime/api/v3/getroutes")
    client = FakeClient(httpx.ReadTimeout("slow", request=request), routes_payload())
    service = CtaBusTrackerService(
        make_settings(
            cta_tracker_retries=1,
            cta_tracker_retry_backoff_seconds=0.0,
        ),
        client=client,
    )

    snapshot = service.get_routes(now=NOW)

    assert [route.route for route in snapshot.items] == ["1", "X9"]
    assert len(client.calls) == 2


def test_transient_upstream_5xx_is_retried_once() -> None:
    client = FakeClient(
        FakeResponse({"error": "temporary"}, status_code=503), routes_payload()
    )
    service = CtaBusTrackerService(
        make_settings(
            cta_tracker_retries=1,
            cta_tracker_retry_backoff_seconds=0.0,
        ),
        client=client,
    )

    snapshot = service.get_routes(now=NOW)

    assert [route.route for route in snapshot.items] == ["1", "X9"]
    assert len(client.calls) == 2


def test_auth_and_rate_limit_errors_are_not_retried() -> None:
    auth_payload = {
        "bustime-response": {"error": [{"msg": "Invalid API access key supplied"}]}
    }
    rate_payload = {
        "bustime-response": {"error": [{"msg": "Transaction limit for current day has been exceeded."}]}
    }

    for payload, expected in (
        (auth_payload, TrackerAuthError),
        (rate_payload, TrackerRateLimitError),
    ):
        client = FakeClient(payload, routes_payload())
        service = CtaBusTrackerService(
            make_settings(
                cta_tracker_retries=2,
                cta_tracker_retry_backoff_seconds=0.0,
            ),
            client=client,
        )

        with pytest.raises(expected):
            service.get_routes(now=NOW)

        assert len(client.calls) == 1


def test_missing_api_key_is_configuration_error() -> None:
    client = FakeClient()
    service = CtaBusTrackerService(make_settings(cta_bus_tracker_api_key=None), client=client)

    with pytest.raises(TrackerConfigurationError):
        service.get_routes(now=NOW)

    assert client.calls == []


def test_realtime_cache_expires_and_refetches() -> None:
    client = FakeClient(vehicles_payload(), {"bustime-response": {}})
    service = CtaBusTrackerService(
        make_settings(cta_tracker_realtime_cache_ttl_seconds=15), client=client
    )

    first = service.get_vehicles(["1", "X9"], now=NOW)
    cached = service.get_vehicles(["1", "X9"], now=NOW.replace(second=10))
    expired = service.get_vehicles(["1", "X9"], now=NOW.replace(second=16))

    assert len(first.items) == 2
    assert cached.served_from_cache is True
    assert expired.status == "empty"
    assert len(client.calls) == 2


def test_minimum_request_interval_throttles_distinct_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(tracker_module.time, "sleep", lambda seconds: sleeps.append(seconds))
    client = FakeClient({"bustime-response": {}}, {"bustime-response": {}})
    service = CtaBusTrackerService(
        make_settings(cta_tracker_min_request_interval_seconds=1.0), client=client
    )

    service.get_vehicles("1", now=NOW)
    service.get_vehicles("2", now=NOW)

    assert len(client.calls) == 2
    assert sleeps and sleeps[0] > 0
