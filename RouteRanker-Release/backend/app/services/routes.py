"""Known-route catalog derived from frozen P2 training rows.

The selected model encodes ``route`` categorically using training rows only.
This catalog reproduces that known-route set from frozen preprocessing
evidence without loading the model artifact.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from ..core.config import Settings

from .history import normalize_route

TRAIN_SPLIT = "train"
REQUIRED_COLUMNS = ("route", "split")


@dataclass(frozen=True)
class KnownRouteCatalog:
    """Immutable set of routes known to the selected training partition."""

    routes: frozenset[str]

    @classmethod
    def from_csv(cls, path: Path) -> "KnownRouteCatalog":
        routes: set[str] = set()
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            missing = [column for column in REQUIRED_COLUMNS if column not in (reader.fieldnames or [])]
            if missing:
                raise ValueError(f"route catalog CSV is missing required columns: {missing}")
            for row in reader:
                if (row["split"] or "").strip() == TRAIN_SPLIT:
                    routes.add(normalize_route(row["route"] or ""))
        return cls(routes=frozenset(routes))

    @classmethod
    def from_settings(cls, settings: Settings) -> "KnownRouteCatalog":
        if settings.cta_processed_dir is None or settings.p2_features_file is None:
            raise ValueError("processed directory and P2 feature file must be configured")
        return cls.from_csv(settings.cta_processed_dir / settings.p2_features_file)

    def supports(self, route: str) -> bool:
        return route in self.routes
