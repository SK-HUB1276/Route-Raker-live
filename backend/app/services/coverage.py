"""Frozen target-date coverage loaded from the preprocessing manifest."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ..core.config import Settings


@dataclass(frozen=True)
class FrozenCoverage:
    """Inclusive frozen target window for one-day-ahead requests."""

    start: date
    end: date

    @classmethod
    def from_json(cls, path: Path) -> "FrozenCoverage":
        payload = json.loads(path.read_text(encoding="utf-8"))
        window = payload["frozen_target_window"]
        return cls(start=date.fromisoformat(window["start"]), end=date.fromisoformat(window["end"]))

    @classmethod
    def from_settings(cls, settings: Settings) -> "FrozenCoverage":
        if settings.cta_processed_dir is None or settings.preprocessing_manifest is None:
            raise ValueError("processed directory and preprocessing manifest must be configured")
        return cls.from_json(settings.cta_processed_dir / settings.preprocessing_manifest)

    def contains(self, target_date: date) -> bool:
        return self.start <= target_date <= self.end
