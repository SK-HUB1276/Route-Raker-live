"""Opt-in read-only reproduction of frozen p2_rf_demand prediction evidence.

This verification test does not modify application functionality and does not
create endpoints. Default pytest runs skip it; frozen artifacts are loaded and
predictions are recomputed only when explicitly enabled.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.core.config import get_settings
from app.services.model_loading import load_model_read_only

RTOL = 1e-9
ATOL = 1e-6
SELECTED_METHOD = "p2_rf_demand"
TRAINING_REPORT_NAME = "training_evaluation_report.json"
EXPECTED_TRAINING_REPORT_SHA256 = "96b2bd44414eaa3c237abeae1931ee5d24871d679bace6d42924cd732dc98297"
EVIDENCE_FILES = (
    "validation_predictions.csv",
    "test_predictions.csv",
    "validation_results.csv",
    "test_results.csv",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_training_report(artifact_root: Path) -> dict[str, Any]:
    report_path = artifact_root / TRAINING_REPORT_NAME
    actual = _sha256(report_path)
    if actual != EXPECTED_TRAINING_REPORT_SHA256:
        raise AssertionError(f"training report SHA256 mismatch: {actual}")
    return json.loads(report_path.read_text(encoding="utf-8"))


def _verify_evidence_paths(report: dict[str, Any], artifact_root: Path) -> dict[str, Path]:
    resolved_root = artifact_root.resolve(strict=True)
    paths: dict[str, Path] = {}
    for name in EVIDENCE_FILES:
        recorded = report["outputs"][name]
        path = Path(recorded["path"]).resolve(strict=True)
        if path.parent != resolved_root:
            raise AssertionError(f"{name} is outside the frozen artifact root: {path}")
        actual = _sha256(path)
        if actual != recorded["sha256"]:
            raise AssertionError(f"{name} SHA256 mismatch: {actual}")
        paths[name] = path
    return paths


def _metric_values(actual: np.ndarray, predicted: np.ndarray) -> dict[str, float]:
    gap = predicted - actual
    abs_error = np.abs(gap)
    return {
        "abs_error_sum": float(abs_error.sum()),
        "actual_sum": float(actual.sum()),
        "MAE": float(abs_error.mean()),
        "RMSE": float(np.sqrt(np.square(gap).mean())),
        "WAPE_percent": float(100.0 * abs_error.sum() / actual.sum()),
    }


def _reproduce_split(
    readiness: Any,
    predictions_path: Path,
    results_path: Path,
    split: str,
) -> None:
    evidence = pd.read_csv(predictions_path, dtype={"route": str}, low_memory=False)
    method_rows = evidence.loc[evidence["method"] == SELECTED_METHOD]
    if method_rows.empty:
        raise AssertionError(f"no {SELECTED_METHOD} evidence rows in {predictions_path.name}")

    eligible = method_rows.loc[method_rows["eligible"] == 1]
    withheld = method_rows.loc[method_rows["eligible"] == 0]
    frame = eligible.loc[:, list(readiness.contract.names)]

    if frame.isna().any().any():
        raise AssertionError(f"missing input feature values in {predictions_path.name}")
    if not withheld["prediction"].isna().all():
        raise AssertionError("withheld evidence rows contain numeric predictions")

    reproduced = np.maximum(readiness.pipeline.predict(frame), 0.0)
    expected = eligible["prediction"].to_numpy(dtype=float)
    actual = eligible["rides"].to_numpy(dtype=float)

    if len(reproduced) != len(expected):
        raise AssertionError("prediction count does not match eligible evidence row count")
    if not np.isfinite(reproduced).all():
        raise AssertionError("reproduced predictions contain non-finite values")
    if not (reproduced >= 0.0).all():
        raise AssertionError("reproduced predictions contain negative values")

    differences = np.abs(reproduced - expected)
    within = np.isclose(reproduced, expected, rtol=RTOL, atol=ATOL)
    exact = reproduced == expected
    mismatched = np.flatnonzero(~within)
    metrics = _metric_values(actual, reproduced)

    results = pd.read_csv(results_path)
    result_rows = results.loc[results["method"] == SELECTED_METHOD]
    if len(result_rows) != 1:
        raise AssertionError(f"expected one {SELECTED_METHOD} row in {results_path.name}")
    result_row = result_rows.iloc[0]

    assert int(result_row["target_rows"]) == len(method_rows)
    assert int(result_row["scored_rows"]) == len(eligible)
    assert int(result_row["withheld_rows"]) == len(withheld)
    assert within.all(), f"{split}: {len(mismatched)} predictions differ beyond tolerance"

    for name, value in metrics.items():
        assert np.isclose(float(result_row[name]), value, rtol=RTOL, atol=ATOL), (
            f"{split}: recomputed {name} {value} differs from frozen {result_row[name]}"
        )

    print(f"SPLIT {split}")
    print(f"  target_rows={len(method_rows)} scored_rows={len(eligible)} withheld_rows={len(withheld)}")
    print(f"  routes={eligible['route'].nunique()} date_range={eligible['date'].min()}..{eligible['date'].max()}")
    print(f"  exact_matches={int(exact.sum())} tolerance_matches={int(within.sum())}")
    print(f"  max_abs_diff={float(differences.max()):.12g} mean_abs_diff={float(differences.mean()):.12g}")
    print(f"  finite={bool(np.isfinite(reproduced).all())} nonnegative={bool((reproduced >= 0.0).all())}")
    print(f"  mismatched_rows={len(mismatched)}")
    if len(mismatched):
        for index in mismatched[:5]:
            row = eligible.iloc[int(index)]
            print(
                f"    MISMATCH route={row['route']} date={row['date']} "
                f"expected={expected[index]!r} reproduced={reproduced[index]!r} "
                f"abs_diff={differences[index]!r}"
            )
    print(f"  recomputed_metrics={metrics}")


@pytest.mark.skipif(
    os.getenv("ROUTERANKER_FROZEN_PREDICTION_REPRODUCTION") != "1",
    reason="frozen prediction reproduction is opt-in",
)
def test_frozen_predictions_are_reproduced_read_only():
    settings = get_settings()
    if settings.artifact_root is None:
        pytest.skip("frozen artifact root is not configured")

    artifact_root = settings.artifact_root
    report = _load_training_report(artifact_root)
    paths = _verify_evidence_paths(report, artifact_root)
    readiness = load_model_read_only(settings)

    assert readiness.ready is True
    assert readiness.contract.names == tuple(readiness.bundle.feature_columns)

    _reproduce_split(
        readiness,
        paths["validation_predictions.csv"],
        paths["validation_results.csv"],
        "validation",
    )
    _reproduce_split(
        readiness,
        paths["test_predictions.csv"],
        paths["test_results.csv"],
        "test",
    )
