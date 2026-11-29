"""Read-only access to the frozen CTA ridership CSV.

The source is opened for reading only. It is never copied, renamed, moved,
overwritten, or scanned for writes. Observations are held only in the memory of
the repository instance; there is no process-wide cache.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from ..core.config import Settings

SOURCE_DATE_FORMAT = "%m/%d/%Y"
REQUIRED_COLUMNS = ("route", "date", "rides")


def normalize_route(raw: str) -> str:
    """Normalize only surrounding whitespace; route identity stays exact."""
    route = raw.strip()
    if not route:
        raise ValueError("route identifier must not be empty")
    return route


def parse_source_date(raw: str) -> date:
    """Parse the original CTA CSV date format exactly."""
    return datetime.strptime(raw.strip(), SOURCE_DATE_FORMAT).date()


def parse_rides(raw: str) -> float:
    """Parse comma-formatted ridership while preserving valid zero values."""
    value = int(raw.strip().replace(",", ""))
    if value < 0:
        raise ValueError("rides must be non-negative")
    return float(value)


@dataclass(frozen=True)
class CtaHistoryRepository:
    """Immutable in-memory index of exact route/date ridership observations."""

    path: Path
    observations: Mapping[tuple[str, date], float]

    @classmethod
    def from_csv(cls, path: Path) -> "CtaHistoryRepository":
        observations: dict[tuple[str, date], float] = {}
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            missing = [column for column in REQUIRED_COLUMNS if column not in (reader.fieldnames or [])]
            if missing:
                raise ValueError(f"history CSV is missing required columns: {missing}")

            for line_number, row in enumerate(reader, start=2):
                try:
                    route = normalize_route(row["route"] or "")
                    observation_date = parse_source_date(row["date"] or "")
                    rides = parse_rides(row["rides"] or "")
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"invalid history row at line {line_number}: {exc}") from exc

                key = (route, observation_date)
                if key in observations:
                    raise ValueError(f"duplicate route/date observation at line {line_number}")
                observations[key] = rides

        return cls(path=path, observations=MappingProxyType(observations))

    @classmethod
    def from_settings(cls, settings: Settings) -> "CtaHistoryRepository":
        if settings.history_root is None or settings.history_file is None:
            raise ValueError("history root and history file must be configured")
        return cls.from_csv(settings.history_root / settings.history_file)

    def get(self, route: str, observation_date: date) -> float | None:
        """Return the exact route/date observation, or None when absent.

        Missing observations are never treated as zero, and no nearest-date
        substitution is performed.
        """
        return self.observations.get((route, observation_date))
