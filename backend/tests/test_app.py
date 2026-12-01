"""Application initialization, docs, OpenAPI, and routing tests."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import create_app


def test_application_initializes(app: FastAPI) -> None:
    assert isinstance(app, FastAPI)
    assert app.title == "RouteRanker API"
    assert app.version == "1.0.0"
    assert "dashboard" in app.description.lower()
    assert app.docs_url == "/docs"
    assert app.openapi_url == "/openapi.json"


def test_docs_are_accessible(client: TestClient) -> None:
    response = client.get("/docs")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_openapi_generates_successfully(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "RouteRanker API"
    assert schema["info"]["version"] == "1.0.0"
    assert "/api/v1/health" in schema["paths"]
    assert "/api/v1/health/ready" in schema["paths"]


def test_api_v1_prefix_is_registered(app: FastAPI) -> None:
    paths = set(app.openapi()["paths"])

    assert "/api/v1/health" in paths
    assert "/api/v1/health/ready" in paths


def test_unknown_route_returns_structured_404(client: TestClient) -> None:
    response = client.get("/this-route-does-not-exist")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found", "code": "not_found"}
