"""Provenance, freshness, dataset policy, and isolation tests."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

import pytest

from app.services import analytics_service as analytics_service_module
from app.services.analytics_common import AnalyticsValidationError
from app.services.analytics_service import AnalyticsService

from analytics_fixtures import (
    EXTRA_ROUTE_ROWS,
    FROZEN_ROWS,
    POST_FREEZE_ROWS,
    build_analytics_settings,
)

COMMON = {"dataset": "frozen_raw", "start_date": date(2024, 8, 1), "end_date": date(2024, 8, 14)}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_meta_is_complete_and_hash_matches_source(tmp_path: Path) -> None:
    settings = build_analytics_settings(tmp_path)
    raw_path = tmp_path / "history" / "cta_ridership.csv"
    before = _sha256(raw_path)

    response = AnalyticsService(settings).routes(
        **COMMON, routes=(), min_observation_days=None
    )
    meta = response.meta

    assert meta.source == "cta_ridership_raw:frozen"
    assert meta.source_hash == before
    assert meta.source_hash == _sha256(raw_path)
    assert meta.generated_at.tzinfo is not None
    assert meta.as_of == date(2024, 8, 14)
    assert meta.frozen is True
    assert meta.row_count == len(FROZEN_ROWS)
    assert meta.route_count == 3
    assert meta.metric_definition
    assert meta.excluded_routes == []
    assert meta.limitations
    assert meta.freshness.threshold_days == settings.ridership_freshness_days
    assert _sha256(raw_path) == before


def test_freshness_is_recomputed_on_cached_responses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = build_analytics_settings(tmp_path)
    service = AnalyticsService(settings)

    monkeypatch.setattr(analytics_service_module, "utc_today", lambda: date(2024, 9, 12))
    first = service.network_summary(**COMMON)
    assert first.meta.freshness.status == "fresh"
    assert first.meta.freshness.age_days == 29
    assert first.meta.freshness.as_of == date(2024, 8, 14)

    monkeypatch.setattr(analytics_service_module, "utc_today", lambda: date(2024, 9, 14))
    second = service.network_summary(**COMMON)
    assert second.network_total_rides == first.network_total_rides
    assert second.meta.freshness.status == "stale"
    assert second.meta.freshness.age_days == 31
    assert second.meta.freshness.as_of == date(2024, 8, 14)


def test_frozen_window_rejects_post_freeze_dates(tmp_path: Path) -> None:
    settings = build_analytics_settings(
        tmp_path, raw_rows=(*FROZEN_ROWS, *POST_FREEZE_ROWS)
    )
    service = AnalyticsService(settings)

    with pytest.raises(AnalyticsValidationError):
        service.network_summary(
            dataset="frozen_raw",
            start_date=date(2026, 9, 29),
            end_date=date(2026, 9, 30),
        )


def test_provisional_raw_is_explicit_and_marked_non_frozen(tmp_path: Path) -> None:
    settings = build_analytics_settings(
        tmp_path, raw_rows=(*FROZEN_ROWS, *POST_FREEZE_ROWS)
    )
    service = AnalyticsService(settings)

    with pytest.raises(AnalyticsValidationError):
        service.network_summary(
            dataset="provisional_raw", start_date=date(2024, 8, 1), end_date=date(2024, 8, 14)
        )

    response = service.network_summary(
        dataset="provisional_raw",
        start_date=date(2026, 9, 29),
        end_date=date(2026, 9, 30),
    )
    assert response.meta.dataset == "provisional_raw"
    assert response.meta.frozen is False
    assert response.meta.source == "cta_ridership_raw:provisional"
    assert response.network_total_rides == 53_484
    assert "not part of the frozen modelling dataset" in " ".join(response.meta.limitations)


def test_quality_expected_route_policy_is_explicit(tmp_path: Path) -> None:
    settings = build_analytics_settings(
        tmp_path, raw_rows=(*FROZEN_ROWS, *EXTRA_ROUTE_ROWS)
    )
    service = AnalyticsService(settings)

    known = service.quality_report(
        **COMMON, expected_routes_source="known_catalog", sample_limit=10
    )
    observed = service.quality_report(
        **COMMON, expected_routes_source="observed", sample_limit=10
    )

    assert known.summary.expected_route_days == 42
    assert observed.summary.expected_route_days == 56
    assert observed.summary.observed_route_days == 35
    assert "known_catalog" in known.meta.metric_definition
    assert "observed" in observed.meta.metric_definition
    assert known.source_hash == observed.source_hash == _sha256(
        tmp_path / "history" / "cta_ridership.csv"
    )


def test_analytics_response_has_no_tracker_fields(tmp_path: Path) -> None:
    settings = build_analytics_settings(tmp_path)
    response = AnalyticsService(settings).route_ranking(
        **COMMON,
        routes=(),
        metric=None,
        direction="desc",
        limit=5,
        min_observation_days=None,
    )
    text = response.model_dump_json().lower()

    assert "vehicle_id" not in text
    assert "route_id" not in text
    assert "destination" not in text
    assert "predictions" not in text
    assert "api_key" not in text
    assert "cta_bus_tracker_api_key" not in text
