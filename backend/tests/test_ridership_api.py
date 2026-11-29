"""API tests for GET /api/v1/ridership/latest using controlled fakes."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import ridership as ridership_module
from app.api.v1.ridership import get_ridership_service
from app.services.cta_socrata import (
    RidershipRecord,
    RidershipSnapshot,
    SocrataAPIError,
    SocrataTimeoutError,
    SocrataValidationError,
)

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)
FETCHED_AT = datetime(2026, 10, 1, 11, 30, tzinfo=timezone.utc)
SOURCE_UPDATED_AT = datetime(2026, 9, 30, 20, 0, tzinfo=timezone.utc)


class FakeRidershipService:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.now: datetime | None = None

    def get_latest(self, now: datetime | None = None) -> Any:
        self.now = now
        if self.error is not None:
            raise self.error
        return self.result


def make_snapshot(*, empty: bool = False) -> RidershipSnapshot:
    if empty:
        return RidershipSnapshot(
            source="socrata:jyb9-n7fm",
            status="empty",
            fetched_at=FETCHED_AT,
            latest_service_date=None,
            records=(),
            source_updated_at=None,
        )
    return RidershipSnapshot(
        source="socrata:jyb9-n7fm",
        status="ok",
        fetched_at=FETCHED_AT,
        latest_service_date=date(2026, 9, 30),
        records=(
            RidershipRecord(route="1", date=date(2026, 9, 30), daytype="W", rides=1642.0),
            RidershipRecord(route="X9", date=date(2026, 9, 30), daytype="A", rides=5942.0),
        ),
        source_updated_at=SOURCE_UPDATED_AT,
    )


def configure(
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    service: FakeRidershipService,
) -> None:
    monkeypatch.setattr(ridership_module, "_utc_now", lambda: NOW)
    app.dependency_overrides[get_ridership_service] = lambda: service


def test_ridership_route_is_registered(app: FastAPI) -> None:
    assert "/api/v1/ridership/latest" in app.openapi()["paths"]


def test_latest_ridership_success(
    app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = FakeRidershipService(make_snapshot())
    configure(app, monkeypatch, service)

    response = client.get("/api/v1/ridership/latest")

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "source",
        "status",
        "fetched_at",
        "latest_service_date",
        "records",
        "record_count",
        "freshness",
    }
    assert payload["source"] == "socrata:jyb9-n7fm"
    assert payload["status"] == "ok"
    assert payload["latest_service_date"] == "2026-09-30"
    assert payload["record_count"] == 2
    assert [(item["route"], item["daytype"], item["rides"]) for item in payload["records"]] == [
        ("1", "W", 1642.0),
        ("X9", "A", 5942.0),
    ]
    assert payload["freshness"]["status"] == "fresh"
    assert payload["freshness"]["age_days"] == 1
    assert payload["freshness"]["threshold_days"] == 30
    assert payload["freshness"]["as_of"] == "2026-10-01"
    assert service.now == NOW


def test_latest_ridership_empty_snapshot(
    app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(app, monkeypatch, FakeRidershipService(make_snapshot(empty=True)))

    response = client.get("/api/v1/ridership/latest")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "empty"
    assert payload["latest_service_date"] is None
    assert payload["records"] == []
    assert payload["record_count"] == 0
    assert payload["freshness"]["status"] == "unknown"
    assert payload["freshness"]["age_days"] is None


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (SocrataTimeoutError("timeout"), 504, "upstream_timeout"),
        (SocrataAPIError("upstream failed"), 502, "upstream_error"),
        (SocrataValidationError("bad data"), 502, "upstream_error"),
    ],
)
def test_latest_ridership_maps_source_errors(
    app: FastAPI,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    configure(app, monkeypatch, FakeRidershipService(error=error))

    response = client.get("/api/v1/ridership/latest")

    assert response.status_code == status_code
    assert response.json()["code"] == code


def test_freshness_uses_chicago_service_date_at_utc_boundary(
    app: FastAPI,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boundary_now = datetime(2026, 10, 1, 2, 0, tzinfo=timezone.utc)
    service = FakeRidershipService(make_snapshot())
    monkeypatch.setattr(ridership_module, "_utc_now", lambda: boundary_now)
    app.dependency_overrides[get_ridership_service] = lambda: service

    response = client.get("/api/v1/ridership/latest")

    assert response.status_code == 200
    payload = response.json()
    assert payload["latest_service_date"] == "2026-09-30"
    assert payload["freshness"]["as_of"] == "2026-09-30"
    assert payload["freshness"]["age_days"] == 0
    assert payload["freshness"]["status"] == "fresh"
