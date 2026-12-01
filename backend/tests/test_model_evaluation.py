"""Deterministic tests for the hash-verified frozen evaluation repository."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.model_evaluation import (
    ModelEvaluationError,
    ModelEvaluationRepository,
    _parse_metric_rows,
)

from forecast_analytics_fixtures import (
    VALIDATION_SUMMARY,
    build_forecast_analytics_fixture,
)


@pytest.fixture()
def repository(tmp_path: Path) -> ModelEvaluationRepository:
    fixture = build_forecast_analytics_fixture(tmp_path)
    return ModelEvaluationRepository(fixture.repository_settings)


def test_repository_exposes_reported_overall_metrics(repository: ModelEvaluationRepository) -> None:
    validation = repository.overall("validation")
    test = repository.overall("test")

    assert validation.target_rows == 6859
    assert validation.scored_rows == 6560
    assert validation.withheld_rows == 299
    assert validation.mae == pytest.approx(342.12684033484794)
    assert validation.rmse == pytest.approx(581.5257565228973)
    assert validation.wape_percent == pytest.approx(6.333739052157899)
    assert validation.wape_valid is True

    assert test.target_rows == 7014
    assert test.scored_rows == 6542
    assert test.withheld_rows == 472
    assert test.mae == pytest.approx(407.563350117166)
    assert test.rmse == pytest.approx(686.7665507614576)
    assert test.wape_percent == pytest.approx(7.853591861051413)


def test_route_metrics_match_frozen_excerpt(repository: ModelEvaluationRepository) -> None:
    route_79 = repository.route_metric("validation", "79")

    assert route_79.route == "79"
    assert (route_79.target_rows, route_79.scored_rows) == (61, 61)
    assert route_79.mae == pytest.approx(1118.2412347799877)
    assert route_79.rmse == pytest.approx(1481.1198891535157)
    assert route_79.wape_percent == pytest.approx(6.650597254807793)

    route_1 = repository.route_metric("test", " 1 ")
    assert route_1.route == "1"
    assert route_1.availability == "scored"
    assert route_1.withheld_rows == 12


def test_coverage_reports_complete_partial_and_unavailable(
    repository: ModelEvaluationRepository,
) -> None:
    records = {item.route: item for item in repository.coverage("validation")}

    assert set(records) == {"1", "79", "X9"}
    assert records["79"].availability == "complete"
    assert records["1"].availability == "partial"
    assert records["1"].withheld_reasons == "lag_1d_boardings:8"
    assert records["X9"].withheld_rows == 8


def test_predictions_preserve_withheld_rows_and_ignore_other_methods(
    repository: ModelEvaluationRepository,
) -> None:
    rows, total, truncated = repository.predictions(
        split="test", route="1", start=None, end=None, limit=100
    )

    assert total == 2
    assert truncated is False
    assert [row.day.isoformat() for row in rows] == ["2026-06-01", "2026-06-02"]
    assert rows[0].eligible is False
    assert rows[0].predicted_demand is None
    assert rows[0].withhold_reason == "lag_1d_boardings,lag_7d_boardings"
    assert rows[0].actual_rides == pytest.approx(1079.0)
    assert rows[1].predicted_demand == pytest.approx(1290.8052801241624)


def test_provenance_carries_artifacts_and_split_ranges(
    repository: ModelEvaluationRepository,
) -> None:
    snapshot = repository.snapshot

    assert snapshot.report_sha256 == repository.snapshot.report_sha256
    assert len(snapshot.report_sha256) == 64
    assert snapshot.split_ranges["matched"]["test"].start.isoformat() == "2026-06-01"
    assert snapshot.split_ranges["matched"]["test"].end.isoformat() == "2026-07-31"
    assert snapshot.split_ranges["demand_full"]["validation"].start.isoformat() == "2026-02-01"
    assert snapshot.selection_basis.test_used_for_selection is False
    assert snapshot.source_fingerprint.mismatch_documented is True
    assert snapshot.artifacts["test_predictions.csv"].rows == 6
    assert snapshot.serving_window.start.isoformat() == "2024-08-01"


def test_wape_is_null_when_actual_sum_is_not_positive() -> None:
    row = dict(VALIDATION_SUMMARY)
    row["actual_sum"] = "0.0"
    row["WAPE_percent"] = ""

    record = _parse_metric_rows([row], "validation", require_family=True)[0]

    assert record.wape_percent is None
    assert record.wape_valid is False
    assert record.wape_invalid_reason == "nonpositive_actual_sum"


def test_modified_artifact_fails_closed(tmp_path: Path) -> None:
    fixture = build_forecast_analytics_fixture(tmp_path)
    target = fixture.settings.artifact_root / "test_results.csv"
    target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(ModelEvaluationError):
        ModelEvaluationRepository(fixture.repository_settings)
