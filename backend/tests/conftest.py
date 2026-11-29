"""Shared pytest fixtures for RouteRanker backend tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture()
def app():
    """Build an app from an isolated settings instance."""
    settings = get_settings()
    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    return application


@pytest.fixture()
def client(app):
    """Return a TestClient bound to the freshly created app."""
    with TestClient(app, raise_server_exceptions=True) as test_client:
        yield test_client
