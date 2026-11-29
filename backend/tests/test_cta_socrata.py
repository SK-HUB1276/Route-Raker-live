"""Tests for the server-side Socrata daily ridership connector."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
from typing import Any

import httpx
import pytest

from app.core.config import get_settings
from app.services.cta_socrata import (
    CtaSocrataService,
    RidershipRecord,
    SocrataAPIError,
    SocrataTimeoutError,
    SocrataValidationError,
    calculate_latest_service_date,
    parse_timestamp,
)

LATEST_RAW = "2026-09-30T00:00:00.000"
UPDATED_RAW = "2026-11-20T20:38:40.883Z"
NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def make_settings(tmp_path: Any, **overrides: Any):
    values: dict[str, Any] = {
        "app_dir": tmp_path / "backend" / "app",
        "ridership_cache_path": (
            tmp_path / "backend" / "data" / "operational" / "ridership" / "latest_cache.json"
        ),
        "socrata_timeout_seconds": 5.0,
        "socrata_retries": 0,
        "socrata_retry_backoff_seconds": 0.0,
    }
    values.update(overrides)
    return replace(get_settings(), **values)


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self._status_code = status_code

    def raise_for_status(self) -> None:
        if self._status_code >= 400:
            request = httpx.Request("GET", "https://data.cityofchicago.org/resource/jyb9-n7fm.json")
            response = httpx.Response(self._status_code, request=request, json={"error": "upstream"})
            raise httpx.HTTPStatusError("upstream error", request=request, response=response)

    def json(self) -> Any:
        return self._payload


class FakeClient:
    def __init__(self, *responses: Any) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    def get(self, url: str, *, params: Any, headers: Any, timeout: Any) -> FakeResponse:
        self.calls.append(
            {
                "url": url,
                "params": dict(params or {}),
                "headers": dict(headers or {}),
                "timeout": timeout,
            }
        )
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, FakeResponse):
            return item
        return FakeResponse(item)

    def close(self) -> None:
        self.closed = True


def latest_payload() -> list[dict[str, str]]:
    return [{"latest_date": LATEST_RAW}]


def record_row(
    route: str = "1",
    rides: str = "1642",
    *,
    date_raw: str = LATEST_RAW,
    daytype: str = "W",
    updated: str = UPDATED_RAW,
) -> dict[str, str]:
    return {
        "route": route,
        "date": date_raw,
        "daytype": daytype,
        "rides": rides,
        "source_updated_at": updated,
    }


def test_successful_retrieval_validates_and_caches(tmp_path: Any) -> None:
    settings = make_settings(tmp_path)
    client = FakeClient(
        latest_payload(),
        [record_row("1", "1642"), record_row("X9", "5942", daytype="A")],
    )
    service = CtaSocrataService(settings, client=client)

    snapshot = service.get_latest(now=NOW)

    assert snapshot.source == "socrata:jyb9-n7fm"
    assert snapshot.status == "ok"
    assert snapshot.fetched_at == NOW
    assert snapshot.latest_service_date == date(2026, 9, 30)
    assert snapshot.source_updated_at == parse_timestamp(UPDATED_RAW)
    assert [(record.route, record.daytype, record.rides) for record in snapshot.records] == [
        ("1", "W", 1642.0),
        ("X9", "A", 5942.0),
    ]
    assert all(isinstance(record.route, str) for record in snapshot.records)
    assert client.calls[0]["params"] == {
        "$select": "max(date) as latest_date",
        "$limit": "1",
    }
    assert client.calls[1]["params"]["$where"] == f"date='{LATEST_RAW}'"
    assert client.calls[1]["timeout"] == 5.0
    assert settings.ridership_cache_path.exists()

    repeated = service.get_latest(now=NOW)
    assert repeated == snapshot
    assert len(client.calls) == 2


def test_pagination_fetches_every_page(tmp_path: Any) -> None:
    settings = make_settings(tmp_path, socrata_page_size=2)
    client = FakeClient(
        latest_payload(),
        [record_row("1"), record_row("2")],
        [record_row("X9", "5942")],
    )
    service = CtaSocrataService(settings, client=client)

    snapshot = service.get_latest(now=NOW)

    assert len(snapshot.records) == 3
    assert [call["params"]["$offset"] for call in client.calls[1:]] == ["0", "2"]
    assert len(client.calls) == 3


def test_empty_response_returns_empty_snapshot(tmp_path: Any) -> None:
    settings = make_settings(tmp_path)
    client = FakeClient([])
    service = CtaSocrataService(settings, client=client)

    snapshot = service.get_latest(now=NOW)

    assert snapshot.status == "empty"
    assert snapshot.latest_service_date is None
    assert snapshot.records == ()
    assert snapshot.source_updated_at is None
    assert len(client.calls) == 1


@pytest.mark.parametrize(
    "bad_row",
    [
        record_row(daytype="X"),
        record_row(rides="-1"),
        record_row(rides="abc"),
        {"date": LATEST_RAW, "daytype": "W", "rides": "10"},
        record_row(date_raw="not-a-date"),
    ],
)
def test_invalid_records_are_rejected(tmp_path: Any, bad_row: dict[str, Any]) -> None:
    settings = make_settings(tmp_path)
    client = FakeClient(latest_payload(), [bad_row])
    service = CtaSocrataService(settings, client=client)

    with pytest.raises(SocrataValidationError, match="invalid ridership payload"):
        service.get_latest(now=NOW)

    assert not settings.ridership_cache_path.exists()


def test_duplicate_route_date_keys_are_rejected(tmp_path: Any) -> None:
    settings = make_settings(tmp_path)
    duplicate = record_row("1")
    client = FakeClient(latest_payload(), [duplicate, duplicate])
    service = CtaSocrataService(settings, client=client)

    with pytest.raises(SocrataValidationError, match="duplicate route/date key"):
        service.get_latest(now=NOW)

    assert not settings.ridership_cache_path.exists()


def test_timeout_is_retried_then_raised(tmp_path: Any) -> None:
    settings = make_settings(tmp_path, socrata_retries=1)
    request = httpx.Request("GET", settings.socrata_resource_url)
    client = FakeClient(
        httpx.ReadTimeout("slow", request=request),
        httpx.ReadTimeout("slow", request=request),
    )
    service = CtaSocrataService(settings, client=client)

    with pytest.raises(SocrataTimeoutError):
        service.get_latest(now=NOW)

    assert len(client.calls) == 2


def test_external_api_failure_is_raised(tmp_path: Any) -> None:
    settings = make_settings(tmp_path)
    client = FakeClient(FakeResponse({"error": "upstream"}, status_code=500))
    service = CtaSocrataService(settings, client=client)

    with pytest.raises(SocrataAPIError, match="HTTP 500"):
        service.get_latest(now=NOW)

    assert len(client.calls) == 1


def test_cache_is_used_until_ttl_expires(tmp_path: Any) -> None:
    settings = make_settings(tmp_path, ridership_cache_ttl_seconds=3600)
    first_client = FakeClient(latest_payload(), [record_row()])
    CtaSocrataService(settings, client=first_client).get_latest(now=NOW)
    assert len(first_client.calls) == 2

    fresh_client = FakeClient()
    fresh_snapshot = CtaSocrataService(settings, client=fresh_client).get_latest(
        now=NOW.replace(minute=30)
    )
    assert fresh_snapshot.fetched_at == NOW
    assert fresh_client.calls == []

    expired_client = FakeClient([{"latest_date": None}])
    expired_snapshot = CtaSocrataService(settings, client=expired_client).get_latest(
        now=NOW.replace(hour=13, minute=1)
    )
    assert expired_snapshot.status == "empty"
    assert len(expired_client.calls) == 1


def test_latest_service_date_uses_actual_maximum_record_date() -> None:
    records = (
        RidershipRecord(route="1", date=date(2026, 9, 29), daytype="W", rides=1.0),
        RidershipRecord(route="X9", date=date(2026, 9, 30), daytype="W", rides=2.0),
    )

    assert calculate_latest_service_date(records) == date(2026, 9, 30)
    assert calculate_latest_service_date(()) is None


def test_latest_date_mismatch_is_rejected(tmp_path: Any) -> None:
    settings = make_settings(tmp_path)
    client = FakeClient(
        [{"latest_date": "2026-09-29T00:00:00.000"}],
        [record_row()],
    )
    service = CtaSocrataService(settings, client=client)

    with pytest.raises(SocrataValidationError, match="latest service date"):
        service.get_latest(now=NOW)
