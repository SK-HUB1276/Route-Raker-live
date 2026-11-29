"""Forecast orchestration for the frozen p2_rf_demand serving model.

This module does not duplicate Phase 3 feature generation or Phase 4B.1 model
loading. It composes the existing services, applies the approved nonnegative
floor outside the fitted pipeline, and caches a verified forecast context so
frozen artifacts are not loaded on every request.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from ..core.config import Settings
from .historical_features import UNSUPPORTED_ROUTE, HistoricalFeatureService
from .history import normalize_route
from .model_loading import ModelLoadError, ModelReadiness, load_model_read_only

MODEL_ID = "p2_rf_demand"
FORECAST_HORIZON = 1


class ForecastRequestError(ValueError):
    """Raised when a forecast request cannot be served under frozen coverage."""


class ForecastUnavailableError(RuntimeError):
    """Raised when model, artifact, or feature context cannot serve a forecast."""


@dataclass(frozen=True)
class SuccessfulForecast:
    """Domain result for a scored one-day-ahead forecast."""

    route: str
    target_date: date
    predicted_demand: float
    model_id: str = MODEL_ID
    forecast_horizon: int = FORECAST_HORIZON


@dataclass(frozen=True)
class WithheldForecast:
    """Domain result preserving a Phase 3 withholding reason."""

    route: str
    target_date: date
    reason_code: str
    message: str


ForecastOutcome = SuccessfulForecast | WithheldForecast


@dataclass(frozen=True)
class ForecastContext:
    """Verified services required to serve a forecast."""

    features: HistoricalFeatureService
    model: ModelReadiness


@dataclass(frozen=True)
class ForecastService:
    """Orchestrate Phase 3 features and the selected frozen pipeline."""

    context: ForecastContext

    def forecast(self, route: str, target_date: date) -> ForecastOutcome:
        try:
            normalized_route = normalize_route(route)
        except ValueError as exc:
            raise ForecastRequestError(str(exc)) from exc

        try:
            feature_result = self.context.features.generate(normalized_route, target_date)
        except ValueError as exc:
            raise ForecastRequestError(str(exc)) from exc
        except RuntimeError as exc:
            raise ForecastUnavailableError("historical feature generation failed") from exc

        if feature_result.is_withheld:
            reason = feature_result.withhold_reason or "withheld"
            return WithheldForecast(
                route=feature_result.route,
                target_date=feature_result.target_date,
                reason_code=reason,
                message=_withhold_message(reason, feature_result.route),
            )

        if feature_result.features is None:
            raise ForecastUnavailableError("feature generation returned no features")

        contract = self.context.model.contract
        try:
            contract.validate_row(feature_result.features)
        except ValueError as exc:
            raise ForecastUnavailableError(
                "generated feature row does not match the frozen contract"
            ) from exc

        contract_names = list(contract.names)
        frame = pd.DataFrame([dict(feature_result.features)], columns=contract_names)
        if tuple(frame.columns) != contract.names or len(frame) != 1:
            raise ForecastUnavailableError("feature frame does not match the frozen contract")
        if frame.isna().any().any():
            raise ForecastUnavailableError("feature frame contains missing values")

        try:
            predictions = np.maximum(
                self.context.model.pipeline.predict(frame[contract_names]), 0.0
            )
        except Exception as exc:
            raise ForecastUnavailableError("model prediction failed") from exc

        array = np.asarray(predictions, dtype=float)
        if array.shape != (1,):
            raise ForecastUnavailableError("model must return exactly one prediction")
        if not np.isfinite(array).all():
            raise ForecastUnavailableError("model returned a non-finite prediction")
        if not (array >= 0.0).all():
            raise ForecastUnavailableError("model returned a negative prediction")

        return SuccessfulForecast(
            route=feature_result.route,
            target_date=feature_result.target_date,
            predicted_demand=float(array[0]),
        )


def _withhold_message(reason_code: str, route: str) -> str:
    if reason_code == UNSUPPORTED_ROUTE:
        return (
            f"Route {route} is not supported by the frozen training data; "
            "no forecast was generated."
        )
    return (
        "Required historical ridership observations are unavailable for this "
        "route and target date; no forecast was generated."
    )


_CONTEXT_CACHE: dict[Settings, ForecastContext] = {}
_CONTEXT_LOCK = threading.Lock()


def _build_forecast_context(settings: Settings) -> ForecastContext:
    try:
        features = HistoricalFeatureService.from_settings(settings)
        model = load_model_read_only(settings)
    except (ModelLoadError, ValueError, OSError, RuntimeError) as exc:
        raise ForecastUnavailableError("forecast model or history is unavailable") from exc
    if not model.ready:
        raise ForecastUnavailableError("forecast model is not ready")
    return ForecastContext(features=features, model=model)


def get_forecast_context(settings: Settings) -> ForecastContext:
    """Return a process-cached verified context for the given settings."""
    with _CONTEXT_LOCK:
        context = _CONTEXT_CACHE.get(settings)
        if context is None:
            context = _build_forecast_context(settings)
            _CONTEXT_CACHE[settings] = context
        return context


def clear_forecast_context_cache() -> None:
    """Clear cached readiness. Intended for tests and controlled reloads."""
    with _CONTEXT_LOCK:
        _CONTEXT_CACHE.clear()
