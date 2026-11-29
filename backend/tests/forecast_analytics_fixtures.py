r"""Controlled Phase 7 artifacts built from exact frozen report excerpts.

Every numeric value and withholding string in this module is copied from
``D:\springboard\data\processed\models``. The surrounding report is rewritten
with hashes of these small excerpts so tests stay deterministic and never read,
copy, or modify the real frozen artifacts.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Mapping

from app.core.config import Settings
from app.services.model_evaluation import (
    EXPECTED_TRAINING_REPORT_SHA256,
    PER_ROUTE_COLUMNS,
    PREDICTION_COLUMNS,
    RESULT_COLUMNS,
    WITHHELD_COLUMNS,
    ModelEvaluationArtifactSettings,
)
from app.services.model_loading import (
    EXPECTED_BUNDLE_SHA256,
    EXPECTED_CONTRACT_SHA256,
    EXPECTED_MODEL_SHA256,
)

from optimization_fixtures import build_optimization_settings

Row = Mapping[str, str]

VALIDATION_SUMMARY: dict[str, str] = {
    "method": "p2_rf_demand",
    "policy": "p2",
    "family": "rf_demand",
    "split": "validation",
    "target_rows": "6859",
    "scored_rows": "6560",
    "abs_error_sum": "2244352.0725966026",
    "actual_sum": "35434868.0",
    "MAE": "342.12684033484794",
    "RMSE": "581.5257565228973",
    "WAPE_percent": "6.333739052157899",
    "withheld_rows": "299",
    "withheld_fraction": "0.04359236040239102",
    "withheld_reasons": (
        "lag_1d_boardings:292; "
        "lag_7d_boardings,lag_14d_boardings,lag_21d_boardings,lag_28d_boardings_no_donor:1; "
        "lag_14d_boardings,lag_21d_boardings:1; lag_21d_boardings:1; lag_7d_boardings:1; "
        "lag_1d_boardings,lag_7d_boardings:1; lag_7d_boardings,lag_14d_boardings:1; "
        "lag_1d_boardings,lag_14d_boardings:1"
    ),
}

TEST_SUMMARY: dict[str, str] = {
    "method": "p2_rf_demand",
    "policy": "p2",
    "family": "rf_demand",
    "split": "test",
    "target_rows": "7014",
    "scored_rows": "6542",
    "abs_error_sum": "2666279.4364665",
    "actual_sum": "33949809.0",
    "MAE": "407.563350117166",
    "RMSE": "686.7665507614576",
    "WAPE_percent": "7.853591861051413",
    "withheld_rows": "472",
    "withheld_fraction": "0.06729398346164814",
    "withheld_reasons": (
        "lag_1d_boardings:237; lag_21d_boardings:48; lag_7d_boardings:38; "
        "lag_14d_boardings:38; lag_1d_boardings,lag_21d_boardings:37; "
        "lag_1d_boardings,lag_7d_boardings:36; lag_1d_boardings,lag_14d_boardings:36; "
        "lag_7d_boardings,lag_21d_boardings:1; lag_7d_boardings,lag_14d_boardings:1"
    ),
}

ROUTE_SUMMARIES: tuple[dict[str, str], ...] = (
    {
        "route": "1",
        "split": "validation",
        "method": "p2_rf_demand",
        "policy": "p2",
        "target_rows": "42",
        "scored_rows": "34",
        "abs_error_sum": "2387.4923852598176",
        "actual_sum": "42621.0",
        "MAE": "70.22036427234758",
        "RMSE": "86.81648351581016",
        "WAPE_percent": "5.601680826962806",
        "withheld_rows": "8",
        "withheld_fraction": "0.19047619047619047",
        "withheld_reasons": "lag_1d_boardings:8",
        "policy_frame": "p2",
    },
    {
        "route": "79",
        "split": "validation",
        "method": "p2_rf_demand",
        "policy": "p2",
        "target_rows": "61",
        "scored_rows": "61",
        "abs_error_sum": "68212.71532157925",
        "actual_sum": "1025663.0",
        "MAE": "1118.2412347799877",
        "RMSE": "1481.1198891535157",
        "WAPE_percent": "6.650597254807793",
        "withheld_rows": "0",
        "withheld_fraction": "0.0",
        "withheld_reasons": "",
        "policy_frame": "p2",
    },
    {
        "route": "X9",
        "split": "validation",
        "method": "p2_rf_demand",
        "policy": "p2",
        "target_rows": "42",
        "scored_rows": "34",
        "abs_error_sum": "13410.34404822938",
        "actual_sum": "199358.0",
        "MAE": "394.42188377145237",
        "RMSE": "533.588649736696",
        "WAPE_percent": "6.726764939570713",
        "withheld_rows": "8",
        "withheld_fraction": "0.19047619047619047",
        "withheld_reasons": "lag_1d_boardings:8",
        "policy_frame": "p2",
    },
    {
        "route": "1",
        "split": "test",
        "method": "p2_rf_demand",
        "policy": "p2",
        "target_rows": "44",
        "scored_rows": "32",
        "abs_error_sum": "2901.116977599059",
        "actual_sum": "36371.0",
        "MAE": "90.65990554997059",
        "RMSE": "123.11782727659747",
        "WAPE_percent": "7.976456455965079",
        "withheld_rows": "12",
        "withheld_fraction": "0.2727272727272727",
        "withheld_reasons": (
            "lag_1d_boardings:6; lag_1d_boardings,lag_7d_boardings:1; "
            "lag_1d_boardings,lag_14d_boardings:1; lag_1d_boardings,lag_21d_boardings:1; "
            "lag_7d_boardings:1; lag_14d_boardings:1; lag_21d_boardings:1"
        ),
        "policy_frame": "p2",
    },
    {
        "route": "79",
        "split": "test",
        "method": "p2_rf_demand",
        "policy": "p2",
        "target_rows": "61",
        "scored_rows": "61",
        "abs_error_sum": "61604.10691175841",
        "actual_sum": "985179.0",
        "MAE": "1009.9033919960395",
        "RMSE": "1370.6116439929754",
        "WAPE_percent": "6.2530877040373785",
        "withheld_rows": "0",
        "withheld_fraction": "0.0",
        "withheld_reasons": "",
        "policy_frame": "p2",
    },
    {
        "route": "X9",
        "split": "test",
        "method": "p2_rf_demand",
        "policy": "p2",
        "target_rows": "44",
        "scored_rows": "32",
        "abs_error_sum": "11327.354762360279",
        "actual_sum": "159152.0",
        "MAE": "353.9798363237587",
        "RMSE": "480.21021779654995",
        "WAPE_percent": "7.117318514602568",
        "withheld_rows": "12",
        "withheld_fraction": "0.2727272727272727",
        "withheld_reasons": (
            "lag_1d_boardings:6; lag_1d_boardings,lag_7d_boardings:1; "
            "lag_1d_boardings,lag_14d_boardings:1; lag_1d_boardings,lag_21d_boardings:1; "
            "lag_7d_boardings:1; lag_14d_boardings:1; lag_21d_boardings:1"
        ),
        "policy_frame": "p2",
    },
)

PREDICTION_ROWS: tuple[dict[str, str], ...] = (
    {
        "route": "1",
        "date": "2026-04-01",
        "rides": "1431",
        "split": "validation",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "1316.9801854072814",
        "withhold_reason": "",
    },
    {
        "route": "1",
        "date": "2026-04-02",
        "rides": "1319",
        "split": "validation",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "1330.974452628464",
        "withhold_reason": "",
    },
    {
        "route": "79",
        "date": "2026-04-01",
        "rides": "18515",
        "split": "validation",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "16786.05452726762",
        "withhold_reason": "",
    },
    {
        "route": "79",
        "date": "2026-04-02",
        "rides": "16308",
        "split": "validation",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "17770.408349190653",
        "withhold_reason": "",
    },
    {
        "route": "X9",
        "date": "2026-04-01",
        "rides": "5951",
        "split": "validation",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "5040.602760509142",
        "withhold_reason": "",
    },
    {
        "route": "X9",
        "date": "2026-04-02",
        "rides": "4991",
        "split": "validation",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "5715.02065360985",
        "withhold_reason": "",
    },
    {
        "route": "1",
        "date": "2026-04-01",
        "rides": "1431",
        "split": "validation",
        "method": "p1_last_week",
        "eligible": "1",
        "prediction": "1192.0",
        "withhold_reason": "",
    },
    {
        "route": "1",
        "date": "2026-06-01",
        "rides": "1079",
        "split": "test",
        "method": "p2_rf_demand",
        "eligible": "0",
        "prediction": "",
        "withhold_reason": "lag_1d_boardings,lag_7d_boardings",
    },
    {
        "route": "1",
        "date": "2026-06-02",
        "rides": "1436",
        "split": "test",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "1290.8052801241624",
        "withhold_reason": "",
    },
    {
        "route": "79",
        "date": "2026-06-01",
        "rides": "18939",
        "split": "test",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "16162.224514088139",
        "withhold_reason": "",
    },
    {
        "route": "79",
        "date": "2026-06-02",
        "rides": "18228",
        "split": "test",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "18575.66417455273",
        "withhold_reason": "",
    },
    {
        "route": "X9",
        "date": "2026-06-01",
        "rides": "5821",
        "split": "test",
        "method": "p2_rf_demand",
        "eligible": "0",
        "prediction": "",
        "withhold_reason": "lag_1d_boardings,lag_7d_boardings",
    },
    {
        "route": "X9",
        "date": "2026-06-02",
        "rides": "5845",
        "split": "test",
        "method": "p2_rf_demand",
        "eligible": "1",
        "prediction": "5843.869215510683",
        "withhold_reason": "",
    },
)


@dataclass(frozen=True)
class ForecastAnalyticsFixture:
    settings: Settings
    repository_settings: ModelEvaluationArtifactSettings
    report_path: Path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_csv(
    path: Path, columns: tuple[str, ...], rows: Iterable[Row]
) -> tuple[str, int]:
    rows = tuple(rows)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return _sha256(path), len(rows)


def _coverage_rows() -> list[dict[str, str]]:
    return [
        {
            key: row[key]
            for key in (
                "route",
                "method",
                "policy",
                "split",
                "target_rows",
                "scored_rows",
                "withheld_rows",
                "withheld_fraction",
                "withheld_reasons",
            )
        }
        for row in ROUTE_SUMMARIES
    ]


def build_forecast_analytics_fixture(tmp_path: Path) -> ForecastAnalyticsFixture:
    """Build isolated evidence with exact excerpts and matching hashes."""
    settings = build_optimization_settings(tmp_path)
    artifact_dir = tmp_path / "evaluation_artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)

    written: dict[str, tuple[str, int]] = {
        "validation_results.csv": _write_csv(
            artifact_dir / "validation_results.csv", RESULT_COLUMNS, [VALIDATION_SUMMARY]
        ),
        "test_results.csv": _write_csv(
            artifact_dir / "test_results.csv", RESULT_COLUMNS, [TEST_SUMMARY]
        ),
        "per_route_results.csv": _write_csv(
            artifact_dir / "per_route_results.csv", PER_ROUTE_COLUMNS, ROUTE_SUMMARIES
        ),
        "withheld_by_route.csv": _write_csv(
            artifact_dir / "withheld_by_route.csv", WITHHELD_COLUMNS, _coverage_rows()
        ),
        "validation_predictions.csv": _write_csv(
            artifact_dir / "validation_predictions.csv",
            PREDICTION_COLUMNS,
            tuple(row for row in PREDICTION_ROWS if row["split"] == "validation"),
        ),
        "test_predictions.csv": _write_csv(
            artifact_dir / "test_predictions.csv",
            PREDICTION_COLUMNS,
            tuple(row for row in PREDICTION_ROWS if row["split"] == "test"),
        ),
    }

    outputs: dict[str, dict[str, Any]] = {
        filename: {"path": str(artifact_dir / filename), "rows": rows, "sha256": digest}
        for filename, (digest, rows) in written.items()
    }
    outputs.update(
        {
            "feature_contract.json": {
                "path": str(artifact_dir / "feature_contract.json"),
                "sha256": EXPECTED_CONTRACT_SHA256,
            },
            "serving_bundle.joblib": {
                "path": str(artifact_dir / "serving_bundle.joblib"),
                "sha256": EXPECTED_BUNDLE_SHA256,
            },
            "p2_rf_demand.joblib": {
                "path": str(artifact_dir / "p2_rf_demand.joblib"),
                "sha256": EXPECTED_MODEL_SHA256,
            },
        }
    )

    report: dict[str, Any] = {
        "report_type": "cta_model_training_and_evaluation",
        "generated_at_utc": "2026-07-31T00:00:00Z",
        "specification": "RouteRanker Technical Specification v3.8, Section 9.10",
        "mentor_notebook_reference": "Phase 7 controlled fixture",
        "model_training_performed": True,
        "deployment_performed": False,
        "serving_policy": "P2",
        "comparison_policy": "P1",
        "random_seed": 42,
        "selected_serving_method": "p2_rf_demand",
        "selection_basis": {
            "population": "matched validation eligible rows",
            "rule": "lowest validation MAE across six P2 candidates; seasonal baseline retained on tie or win",
            "test_used_for_selection": False,
            "policy_selected_from_specification": True,
        },
        "split_ranges": {
            "matched": {
                "train": ["2025-11-23", "2026-03-31"],
                "validation": ["2026-04-01", "2026-05-31"],
                "test": ["2026-06-01", "2026-07-31"],
            },
            "demand_full": {
                "train": ["2024-08-01", "2026-01-31"],
                "validation": ["2026-02-01", "2026-04-30"],
                "test": ["2026-05-01", "2026-07-31"],
            },
        },
        "source_fingerprint": {
            "actual_sha256": "d61fd1b1c99571140a66f3ff98cf78968a489127ee122191c7433cf75321d09d",
            "specification_sha256": "6a999ea344084036310a779886bc6a72de6bad24cbb696e90822c83a337e608a",
            "matches_specification": False,
            "mismatch_documented": True,
        },
        "frozen_preprocessing_unchanged": True,
        "input_fingerprints": {},
        "outputs": outputs,
        "overall_metrics": {},
        "common_row_metrics": {},
        "special_route_metrics": {},
        "known_unseen_metrics": {},
        "heldout_route_diagnostics": {},
    }
    report_path = artifact_dir / "training_evaluation_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report_hash = _sha256(report_path)

    settings = replace(
        settings,
        artifact_root=artifact_dir,
        training_report="training_evaluation_report.json",
        validation_predictions="validation_predictions.csv",
        test_predictions="test_predictions.csv",
    )
    repository_settings = ModelEvaluationArtifactSettings(
        artifact_root=artifact_dir, expected_report_sha256=report_hash
    )
    return ForecastAnalyticsFixture(settings, repository_settings, report_path)
