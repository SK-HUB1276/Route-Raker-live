"""Read-only, hash-verified access to frozen model evaluation evidence.

Phase 7 exposes only values already present in the selected model's frozen
report and prediction artifacts. This repository verifies artifact hashes and
schemas before parsing, never writes to the artifact root, never loads the
fitted model for analytics, and never recomputes reported performance metrics.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..core.config import Settings
from .coverage import FrozenCoverage
from .history import normalize_route
from .model_loading import (
    EXPECTED_BUNDLE_SHA256,
    EXPECTED_CONTRACT_SHA256,
    EXPECTED_FEATURES,
    EXPECTED_MODEL_SHA256,
    EXPECTED_SELECTED_METHOD,
    EXPECTED_SELECTED_POLICY,
)

TRAINING_REPORT_FILENAME = "training_evaluation_report.json"
VALIDATION_RESULTS_FILENAME = "validation_results.csv"
TEST_RESULTS_FILENAME = "test_results.csv"
PER_ROUTE_RESULTS_FILENAME = "per_route_results.csv"
WITHHELD_BY_ROUTE_FILENAME = "withheld_by_route.csv"
VALIDATION_PREDICTIONS_FILENAME = "validation_predictions.csv"
TEST_PREDICTIONS_FILENAME = "test_predictions.csv"

EXPECTED_TRAINING_REPORT_SHA256 = (
    "96b2bd44414eaa3c237abeae1931ee5d24871d679bace6d42924cd732dc98297"
)

SELECTED_METHOD = EXPECTED_SELECTED_METHOD
SELECTED_POLICY = "p2"
SELECTED_FAMILY = "rf_demand"
SPLITS: tuple[str, ...] = ("validation", "test")
HASH_CHUNK_BYTES = 1024 * 1024

RESULT_COLUMNS: tuple[str, ...] = (
    "method",
    "policy",
    "family",
    "split",
    "target_rows",
    "scored_rows",
    "abs_error_sum",
    "actual_sum",
    "MAE",
    "RMSE",
    "WAPE_percent",
    "withheld_rows",
    "withheld_fraction",
    "withheld_reasons",
)
PER_ROUTE_COLUMNS: tuple[str, ...] = (
    "route",
    "split",
    "method",
    "policy",
    "target_rows",
    "scored_rows",
    "abs_error_sum",
    "actual_sum",
    "MAE",
    "RMSE",
    "WAPE_percent",
    "withheld_rows",
    "withheld_fraction",
    "withheld_reasons",
    "policy_frame",
)
WITHHELD_COLUMNS: tuple[str, ...] = (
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
PREDICTION_COLUMNS: tuple[str, ...] = (
    "route",
    "date",
    "rides",
    "split",
    "method",
    "eligible",
    "prediction",
    "withhold_reason",
)

CSV_ARTIFACTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (VALIDATION_RESULTS_FILENAME, "validation results", RESULT_COLUMNS),
    (TEST_RESULTS_FILENAME, "test results", RESULT_COLUMNS),
    (PER_ROUTE_RESULTS_FILENAME, "per-route results", PER_ROUTE_COLUMNS),
    (WITHHELD_BY_ROUTE_FILENAME, "withheld-by-route coverage", WITHHELD_COLUMNS),
    (VALIDATION_PREDICTIONS_FILENAME, "validation predictions", PREDICTION_COLUMNS),
    (TEST_PREDICTIONS_FILENAME, "test predictions", PREDICTION_COLUMNS),
)


class ModelEvaluationError(RuntimeError):
    """Raised when frozen evaluation evidence cannot be verified or parsed."""


class ModelEvaluationRequestError(ValueError):
    """Raised when an evaluation query is outside verified evidence."""


class ModelEvaluationNotFoundError(ModelEvaluationError):
    """Raised when a requested route has no selected-model evaluation row."""


@dataclass(frozen=True)
class ArtifactProvenance:
    """One hash-verified artifact entry."""

    filename: str
    sha256: str
    rows: int | None
    verified: bool = True


@dataclass(frozen=True)
class Window:
    """Inclusive ISO date window."""

    start: date
    end: date


@dataclass(frozen=True)
class SelectionBasis:
    """Report-backed model selection policy."""

    population: str
    rule: str
    test_used_for_selection: bool
    policy_selected_from_specification: bool


@dataclass(frozen=True)
class SourceFingerprint:
    """Report-backed source fingerprint and specification comparison."""

    actual_sha256: str
    specification_sha256: str
    matches_specification: bool
    mismatch_documented: bool


@dataclass(frozen=True)
class MetricRecord:
    """One reported metric row; values are never recalculated here."""

    route: str | None
    split: str
    policy: str
    family: str | None
    target_rows: int
    scored_rows: int
    withheld_rows: int
    withheld_fraction: float
    abs_error_sum: float
    actual_sum: float
    mae: float | None
    rmse: float | None
    wape_percent: float | None
    wape_valid: bool
    wape_invalid_reason: str | None
    withheld_reasons: str

    @property
    def availability(self) -> str:
        return "scored" if self.scored_rows > 0 else "no_scored_rows"


@dataclass(frozen=True)
class RouteCoverage:
    """Reported route-level prediction coverage."""

    route: str
    split: str
    target_rows: int
    scored_rows: int
    withheld_rows: int
    withheld_fraction: float
    withheld_reasons: str

    @property
    def availability(self) -> str:
        if self.scored_rows == 0:
            return "unavailable"
        if self.withheld_rows > 0:
            return "partial"
        return "complete"


@dataclass(frozen=True)
class PredictionRow:
    """One frozen prediction-artifact row for the selected method."""

    route: str
    day: date
    split: str
    actual_rides: float
    predicted_demand: float | None
    eligible: bool
    withhold_reason: str | None


@dataclass(frozen=True)
class ModelEvaluationSnapshot:
    """All verified, selected-method evaluation evidence."""

    report_sha256: str
    serving_window: Window
    split_ranges: Mapping[str, Mapping[str, Window]]
    selection_basis: SelectionBasis
    source_fingerprint: SourceFingerprint
    artifacts: Mapping[str, ArtifactProvenance]
    overall: Mapping[str, MetricRecord]
    route_metrics: tuple[MetricRecord, ...]
    coverage: tuple[RouteCoverage, ...]
    predictions: Mapping[str, tuple[PredictionRow, ...]]


@dataclass(frozen=True)
class ModelEvaluationArtifactSettings:
    """Explicit inputs for one read-only evaluation load.

    Tests construct this dataclass directly so small, exact artifact excerpts
    can exercise the same verification path. Production uses the frozen
    constants and the configured artifact root.
    """

    artifact_root: Path
    expected_report_sha256: str = EXPECTED_TRAINING_REPORT_SHA256
    report_file: str = TRAINING_REPORT_FILENAME
    validation_results_file: str = VALIDATION_RESULTS_FILENAME
    test_results_file: str = TEST_RESULTS_FILENAME
    per_route_results_file: str = PER_ROUTE_RESULTS_FILENAME
    withheld_by_route_file: str = WITHHELD_BY_ROUTE_FILENAME
    validation_predictions_file: str = VALIDATION_PREDICTIONS_FILENAME
    test_predictions_file: str = TEST_PREDICTIONS_FILENAME
    frozen_window: Window = Window(date(2024, 8, 1), date(2026, 7, 31))

    @classmethod
    def from_settings(cls, settings: Settings) -> "ModelEvaluationArtifactSettings":
        if settings.artifact_root is None:
            raise ModelEvaluationError("frozen artifact root is not configured")

        configured = {
            "report_file": settings.training_report,
            "validation_predictions_file": settings.validation_predictions,
            "test_predictions_file": settings.test_predictions,
        }
        expected = {
            "report_file": TRAINING_REPORT_FILENAME,
            "validation_predictions_file": VALIDATION_PREDICTIONS_FILENAME,
            "test_predictions_file": TEST_PREDICTIONS_FILENAME,
        }
        for key, actual in configured.items():
            if actual is not None and actual != expected[key]:
                raise ModelEvaluationError(
                    f"unexpected configured artifact name for {key}: "
                    f"expected {expected[key]!r}, got {actual!r}"
                )

        try:
            coverage = FrozenCoverage.from_settings(settings)
        except (KeyError, OSError, TypeError, ValueError) as exc:
            raise ModelEvaluationError("frozen serving window is unavailable") from exc
        return cls(
            artifact_root=settings.artifact_root,
            frozen_window=Window(coverage.start, coverage.end),
        )


class ModelEvaluationRepository:
    """Load and query hash-verified frozen evaluation artifacts."""

    def __init__(self, settings: ModelEvaluationArtifactSettings) -> None:
        self._settings = settings
        self._snapshot = self._load()

    @classmethod
    def from_settings(cls, settings: Settings) -> "ModelEvaluationRepository":
        return cls(ModelEvaluationArtifactSettings.from_settings(settings))

    @property
    def snapshot(self) -> ModelEvaluationSnapshot:
        return self._snapshot

    def overall(self, split: str) -> MetricRecord:
        self._require_split(split)
        return self._snapshot.overall[split]

    def route_metric(self, split: str, route: str) -> MetricRecord:
        self._require_split(split)
        normalized = self._normalize_route(route)
        for record in self._snapshot.route_metrics:
            if record.split == split and record.route == normalized:
                return record
        raise ModelEvaluationNotFoundError(
            f"no frozen evaluation row for route {normalized} in {split}"
        )

    def coverage(self, split: str) -> tuple[RouteCoverage, ...]:
        self._require_split(split)
        return tuple(item for item in self._snapshot.coverage if item.split == split)

    def predictions(
        self,
        *,
        split: str,
        route: str,
        start: date | None = None,
        end: date | None = None,
        limit: int = 100,
    ) -> tuple[tuple[PredictionRow, ...], int, bool]:
        self._require_split(split)
        normalized = self._normalize_route(route)
        if start is not None and end is not None and start > end:
            raise ModelEvaluationRequestError("start_date must be on or before end_date")
        if limit < 1 or limit > 500:
            raise ModelEvaluationRequestError("limit must be between 1 and 500")

        matching = tuple(
            row
            for row in self._snapshot.predictions[split]
            if row.route == normalized
            and (start is None or row.day >= start)
            and (end is None or row.day <= end)
        )
        if not matching:
            raise ModelEvaluationNotFoundError(
                f"no frozen prediction rows for route {normalized} in {split}"
            )
        return matching[:limit], len(matching), len(matching) > limit

    # ------------------------------------------------------------------
    # Loading and verification
    # ------------------------------------------------------------------
    def _load(self) -> ModelEvaluationSnapshot:
        settings = self._settings
        report_path = self._resolve(settings.report_file, "training evaluation report")
        report_sha256 = _sha256(report_path)
        if report_sha256 != settings.expected_report_sha256.lower():
            raise ModelEvaluationError("training evaluation report SHA256 mismatch")
        report = _read_json_object(report_path)
        _verify_report(report)

        artifacts: dict[str, ArtifactProvenance] = {
            settings.report_file: ArtifactProvenance(
                filename=settings.report_file, sha256=report_sha256, rows=None
            )
        }
        parsed: dict[str, list[dict[str, str]]] = {}
        for filename, role, required_columns in CSV_ARTIFACTS:
            path = self._resolve(filename, role)
            actual_sha256 = _sha256(path)
            expected = _report_output(report, filename)
            if actual_sha256 != str(expected.get("sha256", "")).lower():
                raise ModelEvaluationError(f"{role} SHA256 mismatch")
            rows = _read_csv_rows(path, required_columns, role)
            expected_rows = expected.get("rows")
            if expected_rows is not None and len(rows) != int(expected_rows):
                raise ModelEvaluationError(f"{role} row count mismatch")
            artifacts[filename] = ArtifactProvenance(
                filename=filename, sha256=actual_sha256, rows=len(rows)
            )
            parsed[filename] = rows

        overall: dict[str, MetricRecord] = {}
        for split, filename in (
            ("validation", settings.validation_results_file),
            ("test", settings.test_results_file),
        ):
            records = _parse_metric_rows(parsed[filename], split, require_family=True)
            if len(records) != 1:
                raise ModelEvaluationError(f"expected one selected-model {split} metric row")
            overall[split] = records[0]

        route_metrics = tuple(
            sorted(
                _parse_metric_rows(
                    parsed[settings.per_route_results_file], None, require_family=False
                ),
                key=lambda item: (item.split, item.route or ""),
            )
        )
        if len({(item.split, item.route) for item in route_metrics}) != len(route_metrics):
            raise ModelEvaluationError("duplicate selected-model route metric rows")

        coverage_records = tuple(
            sorted(
                (
                    _parse_coverage_row(row)
                    for row in parsed[settings.withheld_by_route_file]
                    if row.get("method") == SELECTED_METHOD
                ),
                key=lambda item: (item.split, item.route),
            )
        )
        if len({(item.split, item.route) for item in coverage_records}) != len(coverage_records):
            raise ModelEvaluationError("duplicate selected-model route coverage rows")
        self._cross_check_route_rows(route_metrics, coverage_records)

        predictions = {
            "validation": _parse_prediction_rows(
                parsed[settings.validation_predictions_file],
                "validation",
                _split_bounds(report, "matched", "validation"),
            ),
            "test": _parse_prediction_rows(
                parsed[settings.test_predictions_file],
                "test",
                _split_bounds(report, "matched", "test"),
            ),
        }

        return ModelEvaluationSnapshot(
            report_sha256=report_sha256,
            serving_window=settings.frozen_window,
            split_ranges=_parse_split_ranges(report),
            selection_basis=_parse_selection_basis(report),
            source_fingerprint=_parse_source_fingerprint(report),
            artifacts=artifacts,
            overall=overall,
            route_metrics=route_metrics,
            coverage=coverage_records,
            predictions=predictions,
        )

    def _resolve(self, filename: str, role: str) -> Path:
        if Path(filename).is_absolute() or Path(filename).name != filename:
            raise ModelEvaluationError(f"{role} filename must be a plain artifact name")
        try:
            root = self._settings.artifact_root.expanduser().resolve(strict=True)
        except OSError as exc:
            raise ModelEvaluationError("frozen artifact root is unavailable") from exc
        if not root.is_dir():
            raise ModelEvaluationError("frozen artifact root is not a directory")
        candidate = root / filename
        try:
            resolved = candidate.resolve(strict=True)
        except (FileNotFoundError, OSError) as exc:
            raise ModelEvaluationError(f"{role} artifact is missing") from exc
        if resolved.parent != root or candidate.is_symlink() or not resolved.is_file():
            raise ModelEvaluationError(f"{role} artifact resolves outside the verified root")
        return resolved

    @staticmethod
    def _require_split(split: str) -> None:
        if split not in SPLITS:
            raise ModelEvaluationRequestError(f"unsupported evaluation split: {split}")

    @staticmethod
    def _normalize_route(route: str) -> str:
        try:
            return normalize_route(route)
        except ValueError as exc:
            raise ModelEvaluationRequestError(str(exc)) from exc

    @staticmethod
    def _cross_check_route_rows(
        metrics: Iterable[MetricRecord], coverage: Iterable[RouteCoverage]
    ) -> None:
        coverage_map = {(item.split, item.route): item for item in coverage}
        for metric in metrics:
            match = coverage_map.get((metric.split, metric.route))
            if match is None:
                raise ModelEvaluationError("route metric has no coverage counterpart")
            fields = (
                "target_rows",
                "scored_rows",
                "withheld_rows",
                "withheld_fraction",
                "withheld_reasons",
            )
            for field in fields:
                if getattr(metric, field) != getattr(match, field):
                    raise ModelEvaluationError(f"route {field} mismatch across frozen artifacts")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ModelEvaluationError("training evaluation report is unreadable") from exc
    if not isinstance(payload, dict):
        raise ModelEvaluationError("training evaluation report must contain an object")
    return payload


def _verify_report(report: Mapping[str, Any]) -> None:
    checks = (
        ("report_type", "cta_model_training_and_evaluation"),
        ("selected_serving_method", SELECTED_METHOD),
        ("serving_policy", EXPECTED_SELECTED_POLICY),
    )
    for key, expected in checks:
        if report.get(key) != expected:
            raise ModelEvaluationError(f"unexpected {key} in training evaluation report")
    if report.get("frozen_preprocessing_unchanged") is not True:
        raise ModelEvaluationError("report does not certify unchanged frozen preprocessing")

    selection = report.get("selection_basis")
    if not isinstance(selection, dict):
        raise ModelEvaluationError("report selection_basis is invalid")
    if selection.get("test_used_for_selection") is not False:
        raise ModelEvaluationError("reported test split cannot be used for model selection")
    if selection.get("policy_selected_from_specification") is not True:
        raise ModelEvaluationError("serving policy is not report-backed")

    outputs = report.get("outputs")
    if not isinstance(outputs, dict):
        raise ModelEvaluationError("report outputs are invalid")
    for filename, expected_hash in (
        ("feature_contract.json", EXPECTED_CONTRACT_SHA256),
        ("serving_bundle.joblib", EXPECTED_BUNDLE_SHA256),
        ("p2_rf_demand.joblib", EXPECTED_MODEL_SHA256),
    ):
        entry = outputs.get(filename)
        if not isinstance(entry, dict) or str(entry.get("sha256", "")).lower() != expected_hash:
            raise ModelEvaluationError(f"report hash entry is invalid for {filename}")


def _report_output(report: Mapping[str, Any], filename: str) -> Mapping[str, Any]:
    outputs = report["outputs"]
    entry = outputs.get(filename) if isinstance(outputs, dict) else None
    if not isinstance(entry, dict):
        raise ModelEvaluationError(f"report has no output entry for {filename}")
    return entry


def _read_csv_rows(path: Path, required: tuple[str, ...], role: str) -> list[dict[str, str]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            columns = tuple(reader.fieldnames or ())
            missing = set(required) - set(columns)
            if missing:
                raise ModelEvaluationError(f"{role} is missing columns: {sorted(missing)}")
            return [
                {key: (value or "") for key, value in row.items() if key is not None}
                for row in reader
            ]
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ModelEvaluationError(f"{role} is unreadable") from exc


def _parse_int(value: str, field: str) -> int:
    text = value.strip() if isinstance(value, str) else ""
    try:
        number = int(text)
    except ValueError as exc:
        raise ModelEvaluationError(f"invalid integer for {field}") from exc
    if number < 0:
        raise ModelEvaluationError(f"negative value for {field}")
    return number


def _parse_float(value: str, field: str, *, allow_blank: bool = False) -> float | None:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        if allow_blank:
            return None
        raise ModelEvaluationError(f"missing value for {field}")
    try:
        number = float(text)
    except ValueError as exc:
        raise ModelEvaluationError(f"invalid number for {field}") from exc
    if not math.isfinite(number) or number < 0.0:
        raise ModelEvaluationError(f"invalid nonnegative number for {field}")
    return number


def _parse_bool(value: str, field: str) -> bool:
    text = value.strip() if isinstance(value, str) else ""
    if text in {"1", "True", "true"}:
        return True
    if text in {"0", "False", "false"}:
        return False
    raise ModelEvaluationError(f"invalid boolean for {field}")


def _parse_metric_rows(
    rows: Iterable[Mapping[str, str]], split: str | None, *, require_family: bool
) -> list[MetricRecord]:
    records: list[MetricRecord] = []
    for row in rows:
        if row.get("method") != SELECTED_METHOD:
            continue
        row_split = split or str(row.get("split", ""))
        if row_split not in SPLITS:
            raise ModelEvaluationError("selected metric row has an invalid split")
        if str(row.get("policy", "")).lower() != SELECTED_POLICY:
            raise ModelEvaluationError("selected metric row has an invalid policy")
        family = str(row.get("family", "")) or None
        if require_family and family != SELECTED_FAMILY:
            raise ModelEvaluationError("selected metric row has an invalid family")
        policy_frame = row.get("policy_frame")
        if policy_frame is not None and str(policy_frame).lower() != SELECTED_POLICY:
            raise ModelEvaluationError("selected route metric row has an invalid policy_frame")

        target = _parse_int(str(row.get("target_rows", "")), "target_rows")
        scored = _parse_int(str(row.get("scored_rows", "")), "scored_rows")
        withheld = _parse_int(str(row.get("withheld_rows", "")), "withheld_rows")
        if target != scored + withheld:
            raise ModelEvaluationError("metric row target count does not match scored + withheld")

        fraction = _parse_float(str(row.get("withheld_fraction", "")), "withheld_fraction")
        if fraction is None or fraction > 1.0:
            raise ModelEvaluationError("metric row withheld_fraction is invalid")
        abs_error = _parse_float(str(row.get("abs_error_sum", "")), "abs_error_sum")
        actual_sum = _parse_float(str(row.get("actual_sum", "")), "actual_sum")
        if abs_error is None or actual_sum is None:
            raise ModelEvaluationError("metric row aggregate values are missing")

        mae = _parse_float(str(row.get("MAE", "")), "MAE", allow_blank=scored == 0)
        rmse = _parse_float(str(row.get("RMSE", "")), "RMSE", allow_blank=scored == 0)
        if scored > 0 and (mae is None or rmse is None):
            raise ModelEvaluationError("scored metric row is missing MAE or RMSE")
        if scored == 0 and (mae is not None or rmse is not None):
            raise ModelEvaluationError("unscored metric row must not report MAE or RMSE")

        wape = _parse_float(
            str(row.get("WAPE_percent", "")), "WAPE_percent", allow_blank=True
        )
        if scored == 0:
            if wape is not None:
                raise ModelEvaluationError("unscored metric row must not report WAPE")
            wape_valid = False
            wape_reason: str | None = "no_scored_rows"
        elif actual_sum <= 0.0:
            if wape is not None:
                raise ModelEvaluationError("WAPE reported with a nonpositive actual_sum")
            wape_valid = False
            wape_reason = "nonpositive_actual_sum"
        elif wape is None:
            wape_valid = False
            wape_reason = "missing_wape"
        else:
            wape_valid = True
            wape_reason = None

        records.append(
            MetricRecord(
                route=str(row.get("route")) if "route" in row else None,
                split=row_split,
                policy=SELECTED_POLICY,
                family=family,
                target_rows=target,
                scored_rows=scored,
                withheld_rows=withheld,
                withheld_fraction=fraction,
                abs_error_sum=abs_error,
                actual_sum=actual_sum,
                mae=mae,
                rmse=rmse,
                wape_percent=wape if wape_valid else None,
                wape_valid=wape_valid,
                wape_invalid_reason=wape_reason,
                withheld_reasons=str(row.get("withheld_reasons", "")),
            )
        )
    return records


def _parse_coverage_row(row: Mapping[str, str]) -> RouteCoverage:
    if row.get("method") != SELECTED_METHOD:
        raise ModelEvaluationError("coverage row method is not the selected method")
    if str(row.get("policy", "")).lower() != SELECTED_POLICY:
        raise ModelEvaluationError("coverage row policy is invalid")
    split = str(row.get("split", ""))
    if split not in SPLITS:
        raise ModelEvaluationError("coverage row split is invalid")
    target = _parse_int(str(row.get("target_rows", "")), "target_rows")
    scored = _parse_int(str(row.get("scored_rows", "")), "scored_rows")
    withheld = _parse_int(str(row.get("withheld_rows", "")), "withheld_rows")
    if target != scored + withheld:
        raise ModelEvaluationError("coverage row target count is inconsistent")
    fraction = _parse_float(str(row.get("withheld_fraction", "")), "withheld_fraction")
    if fraction is None or fraction > 1.0:
        raise ModelEvaluationError("coverage row withheld_fraction is invalid")
    return RouteCoverage(
        route=normalize_route(str(row.get("route", ""))),
        split=split,
        target_rows=target,
        scored_rows=scored,
        withheld_rows=withheld,
        withheld_fraction=fraction,
        withheld_reasons=str(row.get("withheld_reasons", "")),
    )


def _parse_prediction_rows(
    rows: Iterable[Mapping[str, str]], split: str, bounds: Window
) -> tuple[PredictionRow, ...]:
    parsed: list[PredictionRow] = []
    for row in rows:
        if row.get("method") != SELECTED_METHOD:
            continue
        row_split = str(row.get("split", ""))
        if row_split != split:
            raise ModelEvaluationError("prediction row split does not match its artifact")
        try:
            day = date.fromisoformat(str(row.get("date", "")))
        except ValueError as exc:
            raise ModelEvaluationError("prediction row date is invalid") from exc
        if not bounds.start <= day <= bounds.end:
            raise ModelEvaluationError("prediction row date is outside its frozen split")
        eligible = _parse_bool(str(row.get("eligible", "")), "eligible")
        actual = _parse_float(str(row.get("rides", "")), "rides")
        if actual is None:
            raise ModelEvaluationError("prediction row actual rides are missing")
        reason = str(row.get("withhold_reason", "")).strip() or None
        if eligible:
            prediction = _parse_float(str(row.get("prediction", "")), "prediction")
            if prediction is None or reason is not None:
                raise ModelEvaluationError("eligible prediction row is inconsistent")
        else:
            if str(row.get("prediction", "")).strip():
                raise ModelEvaluationError("withheld prediction row contains a prediction")
            prediction = None
            if reason is None:
                raise ModelEvaluationError("withheld prediction row has no reason")
        parsed.append(
            PredictionRow(
                route=normalize_route(str(row.get("route", ""))),
                day=day,
                split=split,
                actual_rides=actual,
                predicted_demand=prediction,
                eligible=eligible,
                withhold_reason=reason,
            )
        )
    return tuple(sorted(parsed, key=lambda item: (item.day, item.route)))


def _parse_window(value: Any, label: str) -> Window:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ModelEvaluationError(f"split range {label} must be a two-date pair")
    try:
        start = date.fromisoformat(str(value[0]))
        end = date.fromisoformat(str(value[1]))
    except ValueError as exc:
        raise ModelEvaluationError(f"split range {label} contains an invalid date") from exc
    if start > end:
        raise ModelEvaluationError(f"split range {label} is reversed")
    return Window(start, end)


def _split_bounds(report: Mapping[str, Any], frame: str, split: str) -> Window:
    ranges = report.get("split_ranges")
    if not isinstance(ranges, dict):
        raise ModelEvaluationError("report split_ranges are invalid")
    frame_data = ranges.get(frame)
    if not isinstance(frame_data, dict):
        raise ModelEvaluationError(f"report split frame {frame} is invalid")
    return _parse_window(frame_data.get(split), f"{frame}.{split}")


def _parse_split_ranges(report: Mapping[str, Any]) -> Mapping[str, Mapping[str, Window]]:
    frames = ("matched", "demand_full")
    splits = ("train", "validation", "test")
    return {
        frame: {split: _split_bounds(report, frame, split) for split in splits}
        for frame in frames
    }


def _parse_selection_basis(report: Mapping[str, Any]) -> SelectionBasis:
    raw = report["selection_basis"]
    return SelectionBasis(
        population=str(raw["population"]),
        rule=str(raw["rule"]),
        test_used_for_selection=bool(raw["test_used_for_selection"]),
        policy_selected_from_specification=bool(raw["policy_selected_from_specification"]),
    )


def _parse_source_fingerprint(report: Mapping[str, Any]) -> SourceFingerprint:
    raw = report.get("source_fingerprint")
    if not isinstance(raw, dict):
        raise ModelEvaluationError("report source_fingerprint is invalid")
    return SourceFingerprint(
        actual_sha256=str(raw["actual_sha256"]),
        specification_sha256=str(raw["specification_sha256"]),
        matches_specification=bool(raw["matches_specification"]),
        mismatch_documented=bool(raw["mismatch_documented"]),
    )
