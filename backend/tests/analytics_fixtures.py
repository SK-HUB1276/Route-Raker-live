r"""Shared fixtures for analytics tests using exact CTA CSV excerpts.

All ride values below are copied verbatim from
``D:\springboard\data\raw\ridership\cta_ridership.csv`` for routes ``1``, ``79``,
and ``X9`` on 2024-08-01 through 2024-08-14, plus exact post-freeze rows on
2026-08-01 through 2026-09-30. No passenger counts are invented.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Sequence

from app.core.config import Settings, get_settings

Row = tuple[str, str, str, str]

WEEK1_ROWS: tuple[Row, ...] = (
    ("1", "2024-08-01", "W", "990"),
    ("1", "2024-08-02", "W", "627"),
    ("1", "2024-08-05", "W", "935"),
    ("1", "2024-08-06", "W", "1,133"),
    ("1", "2024-08-07", "W", "1,290"),
    ("79", "2024-08-01", "W", "15,493"),
    ("79", "2024-08-02", "W", "15,326"),
    ("79", "2024-08-03", "A", "13,426"),
    ("79", "2024-08-04", "U", "10,317"),
    ("79", "2024-08-05", "W", "13,725"),
    ("79", "2024-08-06", "W", "15,058"),
    ("79", "2024-08-07", "W", "15,153"),
    ("X9", "2024-08-01", "W", "5,143"),
    ("X9", "2024-08-02", "W", "4,655"),
    ("X9", "2024-08-05", "W", "4,307"),
    ("X9", "2024-08-06", "W", "4,560"),
    ("X9", "2024-08-07", "W", "4,798"),
)

WEEK2_ROWS: tuple[Row, ...] = (
    ("1", "2024-08-08", "W", "825"),
    ("1", "2024-08-09", "W", "730"),
    ("1", "2024-08-12", "W", "874"),
    ("1", "2024-08-13", "W", "1,146"),
    ("1", "2024-08-14", "W", "1,189"),
    ("79", "2024-08-08", "W", "15,092"),
    ("79", "2024-08-09", "W", "15,208"),
    ("79", "2024-08-10", "A", "11,220"),
    ("79", "2024-08-11", "U", "10,404"),
    ("79", "2024-08-12", "W", "13,952"),
    ("79", "2024-08-13", "W", "14,699"),
    ("79", "2024-08-14", "W", "14,773"),
    ("X9", "2024-08-08", "W", "4,932"),
    ("X9", "2024-08-09", "W", "4,563"),
    ("X9", "2024-08-12", "W", "4,557"),
    ("X9", "2024-08-13", "W", "4,892"),
    ("X9", "2024-08-14", "W", "4,649"),
)

FROZEN_ROWS: tuple[Row, ...] = WEEK1_ROWS + WEEK2_ROWS

# Exact post-freeze CTA rows from the same source, used only for explicit
# provisional_raw coverage tests.
POST_FREEZE_ROWS: tuple[Row, ...] = (
    ("1", "2026-09-29", "W", "1,615"),
    ("1", "2026-09-30", "W", "1,642"),
    ("79", "2026-08-01", "A", "11,377"),
    ("79", "2026-08-02", "U", "11,034"),
    ("79", "2026-09-29", "W", "20,743"),
    ("79", "2026-09-30", "W", "17,386"),
    ("X9", "2026-09-29", "W", "6,156"),
    ("X9", "2026-09-30", "W", "5,942"),
)

# One exact CTA row for route 2, which is absent from the P2 train catalog.
# It is used only to distinguish the two documented quality policies.
EXTRA_ROUTE_ROWS: tuple[Row, ...] = (("2", "2024-08-01", "W", "1,428"),)

KNOWN_ROUTES = ("1", "79", "X9")


def _raw_date(iso_date: str) -> str:
    parsed = date.fromisoformat(iso_date)
    return parsed.strftime("%m/%d/%Y")


def write_raw_csv(path: Path, rows: Iterable[Row] = FROZEN_ROWS) -> Path:
    """Write a raw-schema CSV using the original CTA date and ride formats."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ['"route","date","daytype","rides"']
    for route, iso_date, daytype, rides in rows:
        lines.append(f'"{route}","{_raw_date(iso_date)}","{daytype}","{rides}"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_p2_csv(path: Path, rows: Iterable[Row] = FROZEN_ROWS) -> Path:
    """Write a P2-schema CSV with ISO dates and a train split for known routes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["route,date,daytype,rides,split"]
    for route, iso_date, daytype, rides in rows:
        lines.append(f'"{route}","{iso_date}","{daytype}","{rides}","train"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def build_analytics_settings(
    tmp_path: Path,
    *,
    raw_rows: Iterable[Row] = FROZEN_ROWS,
    p2_rows: Iterable[Row] = FROZEN_ROWS,
) -> Settings:
    """Build isolated Settings pointing at controlled real-data excerpts."""
    history_dir = tmp_path / "history"
    processed_dir = tmp_path / "processed"
    history_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)

    write_raw_csv(history_dir / "cta_ridership.csv", raw_rows)
    write_p2_csv(processed_dir / "daily_forecasting_features_p2.csv", p2_rows)
    (processed_dir / "preprocessing_manifest.json").write_text(
        json.dumps(
            {
                "pipeline": "RouteRanker controlled analytics test",
                "frozen_target_window": {"start": "2024-08-01", "end": "2026-07-31"},
            }
        ),
        encoding="utf-8",
    )

    base = get_settings()
    return replace(
        base,
        history_root=history_dir,
        history_file="cta_ridership.csv",
        cta_processed_dir=processed_dir,
        preprocessing_manifest="preprocessing_manifest.json",
        p2_features_file="daily_forecasting_features_p2.csv",
        analytics_cache_ttl_seconds=300,
        analytics_cache_max_entries=8,
        analytics_max_routes=5,
        analytics_max_points=100,
        analytics_min_observation_days=2,
        analytics_sample_limit=3,
    )


def fixed_utc_today() -> date:
    """Stable service date used by provenance tests."""
    return date(2026, 11, 28)


def fixed_generated_at() -> datetime:
    """Stable timestamp for metadata assertions that require one."""
    return datetime(2026, 11, 28, 12, 0, tzinfo=datetime.now().astimezone().tzinfo)
