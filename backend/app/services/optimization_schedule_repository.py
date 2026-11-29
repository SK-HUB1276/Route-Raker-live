"""Read-only repository for verified GTFS-derived route-day service.

The source is the frozen preprocessing output built from CTA GTFS snapshots.
This repository never parses raw GTFS, never writes to the source tree, and
verifies the file hash recorded in the preprocessing manifest before use.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from types import MappingProxyType
from threading import RLock
from typing import Any, Mapping

from ..core.config import Settings
from .analytics_common import AnalyticsConfigurationError, AnalyticsDataError
from .history import normalize_route

SCHEDULED_SERVICE_FILENAME = "expanded_scheduled_route_day_service.csv"
SOURCE_ID = "cta_gtfs_derived_schedule:frozen"
REQUIRED_COLUMNS = (
    "route",
    "service_date",
    "scheduled_trips",
    "scheduled_service_hours",
    "duration_complete",
    "source_snapshot",
    "archive_available_from",
)
HASH_CHUNK_BYTES = 1024 * 1024

SCHEDULE_LIMITATIONS: tuple[str, ...] = (
    "Scheduled trips and service hours are GTFS-derived service plans, not observed passengers.",
    "GTFS frequencies.txt has no data rows; headway is unavailable and is never inferred.",
    "No verified passenger-capacity, operational-cost, or travel-time source is consumed.",
    "Live Bus Tracker telemetry is never used as schedule or ridership evidence.",
)


@dataclass(frozen=True)
class ScheduledServiceRecord:
    """One verified route/service-date schedule row."""

    route: str
    service_date: date
    scheduled_trips: int
    scheduled_service_hours: float
    duration_complete: bool
    source_snapshot: str
    archive_available_from: date | None


@dataclass(frozen=True)
class ScheduledServiceSnapshot:
    """Immutable parsed view of the verified schedule output."""

    source: str
    path: Path
    source_hash: str
    manifest_hash: str
    manifest_verified: bool
    loaded_at: datetime
    records: Mapping[tuple[str, date], ScheduledServiceRecord]
    routes: frozenset[str]
    min_date: date | None
    max_date: date | None
    row_count: int
    source_snapshots: tuple[str, ...]
    duplicate_keys: tuple[tuple[str, date], ...]
    invalid_row_count: int


class ScheduledServiceRepository:
    """Load and cache the verified schedule CSV by source hash."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = RLock()
        self._cached: ScheduledServiceSnapshot | None = None

    def clear_cache(self) -> None:
        """Drop the process-local snapshot; useful for controlled tests."""
        with self._lock:
            self._cached = None

    def load(self) -> ScheduledServiceSnapshot:
        """Return a verified snapshot, reloading only when file bytes change."""
        path, manifest_path = self._paths()
        source_hash = self._sha256(path)
        with self._lock:
            cached = self._cached
            if cached is not None and cached.source_hash == source_hash:
                return cached
        snapshot = self._load_snapshot(path, manifest_path, source_hash)
        with self._lock:
            self._cached = snapshot
        return snapshot

    def _paths(self) -> tuple[Path, Path]:
        if self._settings.cta_processed_dir is None:
            raise AnalyticsConfigurationError(
                "processed directory must be configured for schedule analytics"
            )
        if self._settings.preprocessing_manifest is None:
            raise AnalyticsConfigurationError(
                "preprocessing manifest must be configured for schedule analytics"
            )
        base = self._settings.cta_processed_dir
        return base / SCHEDULED_SERVICE_FILENAME, base / self._settings.preprocessing_manifest

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
                    digest.update(chunk)
        except OSError as exc:
            raise AnalyticsDataError("GTFS-derived schedule source is unavailable") from exc
        return digest.hexdigest()

    @staticmethod
    def _manifest_output(manifest_path: Path) -> tuple[dict[str, Any], str]:
        try:
            raw = manifest_path.read_bytes()
            payload = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AnalyticsDataError("schedule provenance manifest is unavailable") from exc
        outputs = payload.get("outputs")
        if not isinstance(outputs, dict):
            raise AnalyticsDataError("schedule provenance manifest has no outputs")
        entry = outputs.get(SCHEDULED_SERVICE_FILENAME)
        if not isinstance(entry, dict):
            raise AnalyticsDataError("schedule provenance manifest omits the service file")
        return entry, hashlib.sha256(raw).hexdigest()

    @staticmethod
    def _parse_bool(raw: str) -> bool:
        value = (raw or "").strip().lower()
        if value == "true":
            return True
        if value == "false":
            return False
        raise ValueError("duration_complete must be true or false")

    @classmethod
    def _parse_row(cls, row: Mapping[str, str | None]) -> ScheduledServiceRecord:
        route = normalize_route(row["route"] or "")
        service_date = date.fromisoformat((row["service_date"] or "").strip())
        trips = int((row["scheduled_trips"] or "").strip())
        hours = float((row["scheduled_service_hours"] or "").strip())
        if trips < 0 or hours < 0 or not math.isfinite(hours):
            raise ValueError("schedule values must be finite and non-negative")
        archive_raw = (row["archive_available_from"] or "").strip()
        archive_date = date.fromisoformat(archive_raw) if archive_raw else None
        return ScheduledServiceRecord(
            route=route,
            service_date=service_date,
            scheduled_trips=trips,
            scheduled_service_hours=hours,
            duration_complete=cls._parse_bool(row["duration_complete"] or ""),
            source_snapshot=(row["source_snapshot"] or "").strip(),
            archive_available_from=archive_date,
        )

    def _load_snapshot(
        self, path: Path, manifest_path: Path, source_hash: str
    ) -> ScheduledServiceSnapshot:
        entry, manifest_hash = self._manifest_output(manifest_path)
        expected_hash = str(entry.get("sha256") or "")
        verified = expected_hash == source_hash
        if not verified:
            raise AnalyticsDataError("GTFS-derived schedule hash does not match the manifest")

        records: dict[tuple[str, date], ScheduledServiceRecord] = {}
        duplicates: set[tuple[str, date]] = set()
        invalid_row_count = 0
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                missing = [
                    column for column in REQUIRED_COLUMNS if column not in (reader.fieldnames or [])
                ]
                if missing:
                    raise AnalyticsDataError(
                        f"GTFS-derived schedule is missing required columns: {missing}"
                    )
                for row in reader:
                    try:
                        record = self._parse_row(row)
                    except (TypeError, ValueError, KeyError):
                        invalid_row_count += 1
                        continue
                    key = (record.route, record.service_date)
                    if key in records:
                        duplicates.add(key)
                        continue
                    records[key] = record
        except OSError as exc:
            raise AnalyticsDataError("GTFS-derived schedule source could not be read") from exc

        if duplicates or invalid_row_count:
            raise AnalyticsDataError(
                "GTFS-derived schedule contains duplicate or invalid rows"
            )
        expected_rows = entry.get("rows")
        if expected_rows is not None and int(expected_rows) != len(records):
            raise AnalyticsDataError("GTFS-derived schedule row count does not match the manifest")

        dates = [record.service_date for record in records.values()]
        return ScheduledServiceSnapshot(
            source=SOURCE_ID,
            path=path,
            source_hash=source_hash,
            manifest_hash=manifest_hash,
            manifest_verified=verified,
            loaded_at=datetime.now(timezone.utc),
            records=MappingProxyType(records),
            routes=frozenset({record.route for record in records.values()}),
            min_date=min(dates) if dates else None,
            max_date=max(dates) if dates else None,
            row_count=len(records),
            source_snapshots=tuple(
                sorted({record.source_snapshot for record in records.values() if record.source_snapshot})
            ),
            duplicate_keys=tuple(sorted(duplicates)),
            invalid_row_count=invalid_row_count,
        )
