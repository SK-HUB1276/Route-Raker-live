"""Optional comparison against frozen preprocessing evidence.

Skipped by default so the normal suite uses only controlled temporary fixtures.
Set ``ROUTERANKER_FROZEN_EVIDENCE=1`` and configure the Phase 1 read-only paths
to run these checks.
"""

from __future__ import annotations

import csv
import math
import os
from datetime import date

import pytest

from app.core.config import get_settings
from app.services.historical_features import HistoricalFeatureService

pytestmark = pytest.mark.skipif(
    os.getenv("ROUTERANKER_FROZEN_EVIDENCE") != "1",
    reason="frozen evidence comparison is opt-in",
)


def _settings_or_skip():
    settings = get_settings()
    required = (
        settings.artifact_root,
        settings.feature_contract,
        settings.history_root,
        settings.history_file,
        settings.cta_processed_dir,
        settings.preprocessing_manifest,
        settings.p2_features_file,
    )
    if any(value is None for value in required):
        pytest.skip("read-only frozen paths are not configured")
    return settings


def _find_evidence_row(settings, availability_flag: str):
    path = settings.cta_processed_dir / settings.p2_features_file
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("split") == "train" and row.get("lag_28_available") == availability_flag:
                return row
    pytest.skip(f"no train evidence row found with lag_28_available={availability_flag}")


@pytest.mark.parametrize("availability_flag", ["1", "0"])
def test_generated_row_matches_frozen_p2_features(availability_flag: str) -> None:
    settings = _settings_or_skip()
    service = HistoricalFeatureService.from_settings(settings)
    evidence = _find_evidence_row(settings, availability_flag)

    route = evidence["route"]
    target = date.fromisoformat(evidence["date"])
    result = service.generate(route, target)

    assert result.status == "ok"
    assert result.features is not None
    for name in service.contract.names:
        expected_raw = evidence[name]
        assert expected_raw not in ("", None), f"frozen evidence field {name} is empty"
        actual = result.features[name]
        if name == "route":
            assert actual == expected_raw
        else:
            assert math.isclose(
                float(actual),
                float(expected_raw),
                rel_tol=1e-9,
                abs_tol=1e-6,
            ), f"{name}: generated {actual}, frozen {expected_raw}"
