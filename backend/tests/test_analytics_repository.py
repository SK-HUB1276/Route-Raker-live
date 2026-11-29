"""Repository tests for read-only historical ridership analytics."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path

from app.services.analytics_common import AnalyticsDataset
from app.services.analytics_repository import CtaAnalyticsRepository

from analytics_fixtures import FROZEN_ROWS, WEEK1_ROWS, build_analytics_settings


def _make_repo(tmp_path: Path) -> CtaAnalyticsRepository:
    return CtaAnalyticsRepository(build_analytics_settings(tmp_path))


def test_raw_snapshot_uses_real_rows_and_source_hash(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)

    snapshot = repo.load(AnalyticsDataset.FROZEN_RAW)
    raw_path = tmp_path / "history" / "cta_ridership.csv"

    assert snapshot.source == "cta_ridership_raw:frozen"
    assert snapshot.frozen is True
    assert len(snapshot.observations) == len(FROZEN_ROWS)
    assert len(snapshot.routes) == 3
    assert snapshot.min_date == date(2024, 8, 1)
    assert snapshot.max_date == date(2024, 8, 14)
    assert snapshot.duplicate_keys == ()
    assert snapshot.invalid_row_count == 0
    assert snapshot.zero_ride_count == 0
    assert snapshot.source_hash == hashlib.sha256(raw_path.read_bytes()).hexdigest()


def test_route_and_date_normalization_preserve_identity(tmp_path: Path) -> None:
    snapshot = _make_repo(tmp_path).load(AnalyticsDataset.FROZEN_RAW)

    assert ("X9", date(2024, 8, 1)) in snapshot.keys
    assert ("79", date(2024, 8, 3)) in snapshot.keys
    assert snapshot.by_date[date(2024, 8, 1)][0].daytype == "W"
    assert all(isinstance(item.rides, int) for item in snapshot.observations)


def test_duplicate_keys_are_captured_without_replacing_real_observation(tmp_path: Path) -> None:
    duplicate = WEEK1_ROWS[0]
    settings = build_analytics_settings(tmp_path, raw_rows=(*FROZEN_ROWS, duplicate))
    snapshot = CtaAnalyticsRepository(settings).load(AnalyticsDataset.FROZEN_RAW)

    assert len(snapshot.observations) == len(FROZEN_ROWS)
    assert snapshot.duplicate_keys == ((duplicate[0], date.fromisoformat(duplicate[1])),)


def test_invalid_rows_are_counted_without_blocking_quality_report(tmp_path: Path) -> None:
    settings = build_analytics_settings(tmp_path)
    raw_path = tmp_path / "history" / "cta_ridership.csv"
    raw_path.write_text(
        raw_path.read_text(encoding="utf-8") + '"1","08/15/2024","Q","990"\n',
        encoding="utf-8",
    )
    snapshot = CtaAnalyticsRepository(settings).load(AnalyticsDataset.FROZEN_RAW)

    assert snapshot.invalid_row_count == 1
    assert len(snapshot.observations) == len(FROZEN_ROWS)


def test_p2_snapshot_parses_iso_dates(tmp_path: Path) -> None:
    snapshot = _make_repo(tmp_path).load(AnalyticsDataset.P2_FEATURES)

    assert snapshot.source == "cta_ridership_p2:frozen"
    assert snapshot.frozen is True
    assert ("1", date(2024, 8, 1)) in snapshot.keys
    assert snapshot.min_date == date(2024, 8, 1)
    assert snapshot.max_date == date(2024, 8, 14)


def test_provisional_snapshot_is_marked_non_frozen(tmp_path: Path) -> None:
    snapshot = _make_repo(tmp_path).load(AnalyticsDataset.PROVISIONAL_RAW)

    assert snapshot.source == "cta_ridership_raw:provisional"
    assert snapshot.frozen is False
    assert len(snapshot.observations) == len(FROZEN_ROWS)
