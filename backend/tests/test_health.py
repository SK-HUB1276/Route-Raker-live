"""Health endpoint contract tests."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_liveness_returns_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "routeranker-api",
        "version": "1.0.0",
    }


def test_liveness_contains_expected_fields(client: TestClient) -> None:
    payload = client.get("/health").json()

    assert set(payload) == {"status", "service", "version"}
    assert payload["status"] == "ok"
    assert payload["service"] == "routeranker-api"
    assert payload["version"] == "1.0.0"


def test_readiness_returns_ready(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ready"
    assert payload["service"] == "routeranker-api"
    assert payload["version"] == "1.0.0"
    assert payload["checks"] == {
        "configuration": True,
        "application_directories": True,
        "request_serving": True,
    }
