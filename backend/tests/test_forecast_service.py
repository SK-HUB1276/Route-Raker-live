"""Unit and service tests for forecast orchestration using controlled fakes."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import numpy as np
import pytest

from app.core.config import get_settings
from app.services.contract import FeatureContract
from app.services.forecast import (
    ForecastContext,
    ForecastRequestError,
    ForecastService,
    ForecastUnavailableError,
    SuccessfulForecast,
    WithheldForecast,
    clear_forecast_context_cache,
    get_forecast_context,
)
from app.services.historical_features import UNSUPPORTED_ROUTE, FeatureResult
from app.services.model_loading import EXPECTED_FEATURES, ModelLoadError

TARGET = date(2026, 7, 15)


@pytest.fixture(autouse=True)
def _clear_context_cache():
    clear_forecast_context_cache()
    yield
    clear_forecast_context_cache()


class FakeFeatureService:
    def __init__(self, results: list[Any]) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, date]] = []

    def generate(self, route: str, target_date: date) -> FeatureResult:
        self.calls.append((route, target_date))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class RecordingPipeline:
    def __init__(self, values: list[float]) -> None:
        self.values = values
        self.calls: list[Any] = []

    def predict(self, frame: Any) -> np.ndarray:
        self.calls.append(frame.copy())
        return np.asarray(self.values, dtype=float)


@dataclass(frozen=True)
class FakeReadiness:
    contract: FeatureContract
    pipeline: Any
    ready: bool = True


def _contract() -> FeatureContract:
    return FeatureContract(
        contract_version="controlled-test",
        target="rides",
        selected_policy="P2",
        reporting_delay_days=1,
        names=tuple(EXPECTED_FEATURES),
    )


def _feature_row() -> dict[str, Any]:
    return {
        "route": "1",
        "day_of_week": TARGET.weekday(),
        "month": TARGET.month,
        "is_weekend": int(TARGET.weekday() >= 5),
        "lag_1d_boardings": 1101.0,
        "lag_7d_boardings": 1107.0,
        "lag_14d_boardings": 1114.0,
        "lag_21d_boardings": 1121.0,
        "lag_28d_boardings": 1128.0,
        "seasonal_lag_observations": 4,
        "past_four_same_weekdays_mean": 1117.5,
        "lag_28_available": 1,
    }


def _service(results: list[Any], values: list[float]) -> tuple[ForecastService, FakeFeatureService, RecordingPipeline]:
    contract = _contract()
    features = FakeFeatureService(results)
    pipeline = RecordingPipeline(values)
    return (
        ForecastService(
            ForecastContext(features=features, model=FakeReadiness(contract, pipeline))
        ),
        features,
        pipeline,
    )


def test_successful_forecast_uses_exact_contract_order_and_nonnegative_floor() -> None:
    service, features, pipeline = _service([FeatureResult.ok("1", TARGET, _feature_row())], [-7.25])

    result = service.forecast(" 1 ", TARGET)

    assert isinstance(result, SuccessfulForecast)
    assert result.route == "1"
    assert result.target_date == TARGET
    assert result.predicted_demand == 0.0
    assert result.model_id == "p2_rf_demand"
    assert result.forecast_horizon == 1
    assert features.calls == [("1", TARGET)]
    assert len(pipeline.calls) == 1
    assert len(_contract().names) == 12
    assert tuple(pipeline.calls[0].columns) == _contract().names


def test_withheld_result_never_calls_the_model() -> None:
    service, _, pipeline = _service(
        [FeatureResult.withheld("1", TARGET, "lag_1d_boardings")], [123.0]
    )

    result = service.forecast("1", TARGET)

    assert isinstance(result, WithheldForecast)
    assert result.reason_code == "lag_1d_boardings"
    assert "no forecast was generated" in result.message
    assert pipeline.calls == []


def test_unsupported_route_reason_is_preserved() -> None:
    service, _, _ = _service(
        [FeatureResult.withheld("999", TARGET, UNSUPPORTED_ROUTE)], [123.0]
    )

    result = service.forecast("999", TARGET)

    assert isinstance(result, WithheldForecast)
    assert result.reason_code == UNSUPPORTED_ROUTE
    assert "999" in result.message
    assert "not supported" in result.message


def test_non_finite_prediction_is_rejected() -> None:
    service, _, _ = _service([FeatureResult.ok("1", TARGET, _feature_row())], [np.nan])

    with pytest.raises(ForecastUnavailableError, match="non-finite"):
        service.forecast("1", TARGET)


def test_prediction_count_must_be_exactly_one() -> None:
    service, _, _ = _service(
        [FeatureResult.ok("1", TARGET, _feature_row())], [1.0, 2.0]
    )

    with pytest.raises(ForecastUnavailableError, match="exactly one"):
        service.forecast("1", TARGET)


def test_empty_route_is_a_request_error() -> None:
    service, _, _ = _service([FeatureResult.ok("1", TARGET, _feature_row())], [1.0])

    with pytest.raises(ForecastRequestError, match="must not be empty"):
        service.forecast("   ", TARGET)


def test_out_of_coverage_error_from_phase_three_is_a_request_error() -> None:
    service, _, _ = _service(
        [ValueError("target date is outside frozen coverage")], [1.0]
    )

    with pytest.raises(ForecastRequestError, match="outside frozen coverage"):
        service.forecast("1", TARGET)


def test_context_cache_loads_verified_model_once(tmp_path, monkeypatch) -> None:
    settings = replace(get_settings(), artifact_root=tmp_path)
    fake_features = object()
    fake_model = FakeReadiness(_contract(), RecordingPipeline([1.0]))
    loads: list[str] = []

    monkeypatch.setattr(
        "app.services.forecast.HistoricalFeatureService.from_settings",
        lambda _settings: fake_features,
    )
    monkeypatch.setattr(
        "app.services.forecast.load_model_read_only",
        lambda _settings: loads.append("load") or fake_model,
    )

    first = get_forecast_context(settings)
    second = get_forecast_context(settings)

    assert first is second
    assert first.features is fake_features
    assert first.model is fake_model
    assert loads == ["load"]


def test_failed_model_load_is_not_cached(tmp_path, monkeypatch) -> None:
    settings = replace(get_settings(), artifact_root=tmp_path)
    fake_features = object()
    fake_model = FakeReadiness(_contract(), RecordingPipeline([1.0]))
    outcomes: list[Any] = [ModelLoadError("simulated hash mismatch"), fake_model]

    monkeypatch.setattr(
        "app.services.forecast.HistoricalFeatureService.from_settings",
        lambda _settings: fake_features,
    )

    def _load(_settings: Any) -> Any:
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr("app.services.forecast.load_model_read_only", _load)

    with pytest.raises(ForecastUnavailableError, match="unavailable"):
        get_forecast_context(settings)

    context = get_forecast_context(settings)

    assert context.model is fake_model
    assert outcomes == []
