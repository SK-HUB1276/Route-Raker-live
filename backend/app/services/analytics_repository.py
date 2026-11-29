"""Read-only repository for historical CTA ridership analytics.

The repository never copies or writes source files. It parses approved frozen
CSV datasets into immutable in-memory indexes and records a SHA-256 for
provenance. Duplicate and invalid rows are captured for the data-quality
endpoint instead of being silently dropped.
"""

from __future__ import annotations

import csv
import hashlib
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from ..core.config import Settings
from .analytics_common import (
    DATASET_SOURCES,
    DAYTYPE_VALUES,
    AnalyticsConfigurationError,
    AnalyticsDataError,
    AnalyticsDataset,
)
from .history import normalize_route, parse_rides, parse_source_date

REQUIRED_COLUMNS = ("route", "date", "daytype", "rides")
HASH_CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class RidershipObservation:
    """One observed daily passenger-ridership value."""

    route: str
    date: date
    daytype: str
    rides: int


@dataclass(frozen=True)
class AnalyticsDatasetSnapshot:
    """Immutable parsed view of one approved historical dataset."""

    dataset: AnalyticsDataset
    source: str
    path: Path
    source_hash: str
    signature: str
    frozen: bool
    loaded_at: datetime
    observations: tuple[RidershipObservation, ...]
    by_date: Mapping[date, tuple[RidershipObservation, ...]]
    by_route: Mapping[str, tuple[RidershipObservation, ...]]
    keys: frozenset[tuple[str, date]]
    duplicate_keys: tuple[tuple[str, date], ...]
    invalid_row_count: int
    zero_ride_count: int
    min_date: date | None
    max_date: date | None
    routes: frozenset[str]


class CtaAnalyticsRepository:
    """Load and cache read-only snapshots keyed by file identity."""

    def __init__(self, settings: Settings, *, cache_max_entries: int = 8) -> None:
        self._settings = settings
        self._cache: OrderedDict[str, AnalyticsDatasetSnapshot] = OrderedDict()
        self._cache_max_entries = max(1, cache_max_entries)

    def clear_cache(self) -> None:
        """Drop process-local snapshots; useful for controlled tests."""
        self._cache.clear()

    def load(self, dataset: AnalyticsDataset) -> AnalyticsDatasetSnapshot:
        """Return a parsed snapshot, loading it only when file identity changes."""
        path = self._path(dataset)
        signature = self._signature(path)
        cached = self._cache.get(signature)
        if cached is not None and cached.dataset == dataset:
            self._cache.move_to_end(signature)
            return cached

        snapshot = self._load_snapshot(dataset, path, signature)
        self._cache[signature] = snapshot
        self._cache.move_to_end(signature)
        while len(self._cache) > self._cache_max_entries:
            self._cache.popitem(last=False)
        return snapshot

    def _path(self, dataset: AnalyticsDataset) -> Path:
        if dataset in (AnalyticsDataset.FROZEN_RAW, AnalyticsDataset.PROVISIONAL_RAW):
            if self._settings.history_root is None or self._settings.history_file is None:
                raise AnalyticsConfigurationError(
                    "history root and history file must be configured for analytics"
                )
            return self._settings.history_root / self._settings.history_file
        if self._settings.cta_processed_dir is None or self._settings.p2_features_file is None:
            raise AnalyticsConfigurationError(
                "processed directory and P2 feature file must be configured for analytics"
            )
        return self._settings.cta_processed_dir / self._settings.p2_features_file

    @staticmethod
    def _signature(path: Path) -> str:
        try:
            stat = path.stat()
        except OSError as exc:
            raise AnalyticsDataError("historical ridership source is unavailable") from exc
        return f"{path}|{stat.st_size}|{stat.st_mtime_ns}"

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
                    digest.update(chunk)
        except OSError as exc:
            raise AnalyticsDataError("historical ridership source could not be read") from exc
        return digest.hexdigest()

    @staticmethod
    def _parse_date(raw: str, dataset: AnalyticsDataset) -> date:
        text = raw.strip()
        if dataset == AnalyticsDataset.P2_FEATURES:
            return date.fromisoformat(text)
        return parse_source_date(text)

    @staticmethod
    def _parse_row(
        row: Mapping[str, str | None], dataset: AnalyticsDataset
    ) -> RidershipObservation:
        route = normalize_route(row["route"] or "")
        observation_date = CtaAnalyticsRepository._parse_date(row["date"] or "", dataset)
        daytype = (row["daytype"] or "").strip().upper()
        if daytype not in DAYTYPE_VALUES:
            raise ValueError("daytype must be W, A, or U")
        rides_value = parse_rides(row["rides"] or "")
        if not rides_value.is_integer():
            raise ValueError("rides must be an integer")
        return RidershipObservation(
            route=route,
            date=observation_date,
            daytype=daytype,
            rides=int(rides_value),
        )

    def _load_snapshot(
        self,
        dataset: AnalyticsDataset,
        path: Path,
        signature: str,
    ) -> AnalyticsDatasetSnapshot:
        source_hash = self._sha256(path)
        observations: list[RidershipObservation] = []
        seen_keys: set[tuple[str, date]] = set()
        duplicate_keys: set[tuple[str, date]] = set()
        invalid_row_count = 0

        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                missing = [
                    column for column in REQUIRED_COLUMNS if column not in (reader.fieldnames or [])
                ]
                if missing:
                    raise AnalyticsDataError(
                        f"historical source is missing required columns: {missing}"
                    )
                for row in reader:
                    try:
                        observation = self._parse_row(row, dataset)
                    except (TypeError, ValueError, KeyError):
                        invalid_row_count += 1
                        continue
                    key = (observation.route, observation.date)
                    if key in seen_keys:
                        duplicate_keys.add(key)
                        continue
                    seen_keys.add(key)
                    observations.append(observation)
        except OSError as exc:
            raise AnalyticsDataError("historical ridership source could not be read") from exc

        observations_tuple = tuple(observations)
        by_date_map: dict[date, list[RidershipObservation]] = defaultdict(list)
        by_route_map: dict[str, list[RidershipObservation]] = defaultdict(list)
        for observation in observations_tuple:
            by_date_map[observation.date].append(observation)
            by_route_map[observation.route].append(observation)

        dates = [observation.date for observation in observations_tuple]
        return AnalyticsDatasetSnapshot(
            dataset=dataset,
            source=DATASET_SOURCES[dataset.value],
            path=path,
            source_hash=source_hash,
            signature=signature,
            frozen=dataset is not AnalyticsDataset.PROVISIONAL_RAW,
            loaded_at=datetime.now(timezone.utc),
            observations=observations_tuple,
            by_date=MappingProxyType(
                {key: tuple(value) for key, value in sorted(by_date_map.items())}
            ),
            by_route=MappingProxyType(
                {key: tuple(value) for key, value in sorted(by_route_map.items())}
            ),
            keys=frozenset(seen_keys),
            duplicate_keys=tuple(sorted(duplicate_keys)),
            invalid_row_count=invalid_row_count,
            zero_ride_count=sum(1 for item in observations_tuple if item.rides == 0),
            min_date=min(dates) if dates else None,
            max_date=max(dates) if dates else None,
            routes=frozenset(by_route_map),
        )
