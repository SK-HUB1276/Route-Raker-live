r"""Controlled fixtures using exact CTA ridership and GTFS-derived rows.

Ridership values are copied verbatim from
``D:\springboard\data\raw\ridership\cta_ridership.csv`` for 2026-07-30 and
2026-07-31. Schedule values are copied verbatim from
``D:\springboard\data\processed\cta_v1\expanded_scheduled_route_day_service.csv``
for the same routes and dates. No value is synthesized.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Iterable

from app.core.config import Settings, get_settings
from app.services.optimization_schedule_repository import SCHEDULED_SERVICE_FILENAME

Row = tuple[str, str, str, str]
ScheduleRow = tuple[str, str, int, float, str, str, str]

RIDERSHIP_ROWS: tuple[Row, ...] = (
    ("1", "2026-07-30", "W", "1,163"),
    ("1", "2026-07-31", "W", "818"),
    ("79", "2026-07-30", "W", "18,133"),
    ("79", "2026-07-31", "W", "16,948"),
    ("X9", "2026-07-30", "W", "4,848"),
    ("X9", "2026-07-31", "W", "4,659"),
)

SCHEDULE_ROWS: tuple[ScheduleRow, ...] = (
    (
        "1",
        "2026-07-30",
        59,
        33.333333333333336,
        "True",
        "mdb-389-202607110020",
        "2026-07-11",
    ),
    (
        "1",
        "2026-07-31",
        59,
        33.333333333333336,
        "True",
        "mdb-389-202607110020",
        "2026-07-11",
    ),
    (
        "79",
        "2026-07-30",
        457,
        448.6327777777778,
        "True",
        "mdb-389-202607110020",
        "2026-07-11",
    ),
    (
        "79",
        "2026-07-31",
        457,
        448.6327777777778,
        "True",
        "mdb-389-202607110020",
        "2026-07-11",
    ),
    (
        "X9",
        "2026-07-30",
        102,
        155.15,
        "True",
        "mdb-389-202607110020",
        "2026-07-11",
    ),
    (
        "X9",
        "2026-07-31",
        102,
        155.15,
        "True",
        "mdb-389-202607110020",
        "2026-07-11",
    ),
)

# Exact real rows used only to exercise a documented below-median-trip signal.
GAP_RIDERSHIP_ROWS: tuple[Row, ...] = (
    ("9", "2026-07-30", "W", "18,215"),
    ("9", "2026-07-31", "W", "17,299"),
    ("20", "2026-07-30", "W", "13,843"),
    ("20", "2026-07-31", "W", "13,599"),
    ("79", "2026-07-30", "W", "18,133"),
    ("79", "2026-07-31", "W", "16,948"),
)

GAP_SCHEDULE_ROWS: tuple[ScheduleRow, ...] = (
    ("9", "2026-07-30", 335, 460.09166666666664, "True", "mdb-389-202607110020", "2026-07-11"),
    ("9", "2026-07-31", 335, 460.09166666666664, "True", "mdb-389-202607110020", "2026-07-11"),
    ("20", "2026-07-30", 346, 291.42861111111114, "True", "mdb-389-202607110020", "2026-07-11"),
    ("20", "2026-07-31", 346, 291.42861111111114, "True", "mdb-389-202607110020", "2026-07-11"),
    ("79", "2026-07-30", 457, 448.6327777777778, "True", "mdb-389-202607110020", "2026-07-11"),
    ("79", "2026-07-31", 457, 448.6327777777778, "True", "mdb-389-202607110020", "2026-07-11"),
)

KNOWN_ROUTES = ("1", "79", "X9")
SCHEDULE_COLUMNS = (
    "route",
    "service_date",
    "scheduled_trips",
    "scheduled_service_hours",
    "duration_complete",
    "source_snapshot",
    "archive_available_from",
)


def _raw_date(iso_date: str) -> str:
    return date.fromisoformat(iso_date).strftime("%m/%d/%Y")


def _write_raw_csv(path: Path, rows: Iterable[Row]) -> None:
    lines = ['"route","date","daytype","rides"']
    for route, iso_date, daytype, rides in rows:
        lines.append(
            f'"{route}","{_raw_date(iso_date)}","{daytype}","{rides}"'
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_p2_csv(path: Path, rows: Iterable[Row]) -> None:
    lines = ["route,date,daytype,rides,split"]
    for route, iso_date, daytype, rides in rows:
        lines.append(f'"{route}","{iso_date}","{daytype}","{rides}","train"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_schedule_csv(path: Path, rows: Iterable[ScheduleRow]) -> bytes:
    lines = [",".join(SCHEDULE_COLUMNS)]
    for route, day, trips, hours, complete, snapshot, archive in rows:
        lines.append(
            f"{route},{day},{trips},{hours},{complete},{snapshot},{archive}"
        )
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    path.write_bytes(payload)
    return hashlib.sha256(payload).digest()


def build_optimization_settings(
    tmp_path: Path,
    *,
    ridership_rows: Iterable[Row] = RIDERSHIP_ROWS,
    schedule_rows: Iterable[ScheduleRow] = SCHEDULE_ROWS,
) -> Settings:
    """Build isolated settings with a real data excerpt and matching manifest."""
    history_dir = tmp_path / "history"
    processed_dir = tmp_path / "processed"
    history_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)

    ride_rows = tuple(ridership_rows)
    _write_raw_csv(history_dir / "cta_ridership.csv", ride_rows)
    _write_p2_csv(processed_dir / "daily_forecasting_features_p2.csv", ride_rows)
    rows = tuple(schedule_rows)
    source_hash = _write_schedule_csv(
        processed_dir / SCHEDULED_SERVICE_FILENAME, rows
    ).hex()
    manifest = {
        "pipeline": "RouteRanker controlled optimization test",
        "frozen_target_window": {"start": "2024-08-01", "end": "2026-07-31"},
        "outputs": {
            SCHEDULED_SERVICE_FILENAME: {
                "path": str(processed_dir / SCHEDULED_SERVICE_FILENAME),
                "rows": len(rows),
                "columns": list(SCHEDULE_COLUMNS),
                "sha256": source_hash,
            }
        },
    }
    (processed_dir / "preprocessing_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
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
        analytics_min_observation_days=1,
        analytics_sample_limit=3,
    )
