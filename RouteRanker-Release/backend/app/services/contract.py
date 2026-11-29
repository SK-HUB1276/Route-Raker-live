"""Load and verify the authoritative 12-feature demand contract.

Only ``demand_features_p2`` is used. The 13/14-feature service-options and the
P1 comparison contract are intentionally not implemented.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from ..core.config import Settings

EXPECTED_POLICY = "P2"
EXPECTED_REPORTING_DELAY_DAYS = 1
EXPECTED_FEATURE_COUNT = 12

FEATURE_TYPES: Mapping[str, str] = MappingProxyType(
    {
        "route": "str",
        "day_of_week": "int",
        "month": "int",
        "is_weekend": "int",
        "lag_1d_boardings": "float",
        "lag_7d_boardings": "float",
        "lag_14d_boardings": "float",
        "lag_21d_boardings": "float",
        "lag_28d_boardings": "float",
        "seasonal_lag_observations": "int",
        "past_four_same_weekdays_mean": "float",
        "lag_28_available": "int",
    }
)


@dataclass(frozen=True)
class FeatureContract:
    """Validated immutable view of the frozen demand feature contract."""

    contract_version: str
    target: str
    selected_policy: str
    reporting_delay_days: int
    names: tuple[str, ...]

    @classmethod
    def from_json(cls, path: Path) -> "FeatureContract":
        """Read contract metadata without modifying or loading model artifacts."""
        payload = json.loads(path.read_text(encoding="utf-8"))

        names = tuple(str(name) for name in payload["demand_features_p2"])
        if len(names) != EXPECTED_FEATURE_COUNT:
            raise ValueError(
                f"expected exactly {EXPECTED_FEATURE_COUNT} demand P2 features, got {len(names)}"
            )
        if len(set(names)) != len(names):
            raise ValueError("demand P2 feature contract contains duplicate names")
        if tuple(sorted(names)) != tuple(sorted(FEATURE_TYPES)):
            raise ValueError("demand P2 feature names do not match the approved 12-feature set")
        if payload.get("selected_policy") != EXPECTED_POLICY:
            raise ValueError("selected policy is not P2")
        if payload.get("reporting_delay_days") != EXPECTED_REPORTING_DELAY_DAYS:
            raise ValueError("reporting delay must be exactly one day")
        if payload.get("target") != "rides":
            raise ValueError("contract target must be rides")

        return cls(
            contract_version=str(payload["contract_version"]),
            target=str(payload["target"]),
            selected_policy=str(payload["selected_policy"]),
            reporting_delay_days=int(payload["reporting_delay_days"]),
            names=names,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "FeatureContract":
        if settings.artifact_root is None or settings.feature_contract is None:
            raise ValueError("artifact root and feature contract name must be configured")
        return cls.from_json(settings.artifact_root / settings.feature_contract)

    def validate_row(self, row: Mapping[str, Any]) -> None:
        """Raise unless a generated row matches the approved schema exactly."""
        actual_names = tuple(row.keys())
        if actual_names != self.names:
            raise ValueError(
                "feature row does not match approved order: "
                f"expected {self.names}, got {actual_names}"
            )
        if len(row) != EXPECTED_FEATURE_COUNT:
            raise ValueError(f"expected exactly {EXPECTED_FEATURE_COUNT} features, got {len(row)}")

        for name in self.names:
            value = row[name]
            expected_type = FEATURE_TYPES[name]
            if value is None:
                raise ValueError(f"{name} must not be None")
            if expected_type == "str":
                if not isinstance(value, str) or not value:
                    raise ValueError(f"{name} must be a non-empty string")
            elif expected_type == "int":
                if isinstance(value, bool) or not isinstance(value, int):
                    raise ValueError(f"{name} must be an int")
            elif expected_type == "float":
                if isinstance(value, bool) or not isinstance(value, float):
                    raise ValueError(f"{name} must be a float")
            else:  # pragma: no cover - guarded by FEATURE_TYPES
                raise ValueError(f"unknown expected type for {name}")

        if not 0 <= row["day_of_week"] <= 6:
            raise ValueError("day_of_week must be in 0..6")
        if not 1 <= row["month"] <= 12:
            raise ValueError("month must be in 1..12")
        if row["is_weekend"] not in (0, 1):
            raise ValueError("is_weekend must be 0 or 1")
        if not 0 <= row["seasonal_lag_observations"] <= 4:
            raise ValueError("seasonal_lag_observations must be in 0..4")
        if row["lag_28_available"] not in (0, 1):
            raise ValueError("lag_28_available must be 0 or 1")
