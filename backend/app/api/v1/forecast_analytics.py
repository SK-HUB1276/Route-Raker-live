"""Versioned Phase 7 endpoints for forecasting analytics and provenance.

All evaluation values come from hash-verified frozen artifacts. Forecasts are
generated only through the existing `ForecastService`; no new model logic, live
telemetry, or provisional observation is used.
"""

from __future__ import annotations

import logging
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from ...core.config import Settings, get_settings
from ...schemas.forecast import (
    ForecastSuccessResponse,
    ForecastWithheldResponse,
)
from ...schemas.forecast_analytics import (
    ActualPredictedResponse,
    ActualPredictedRowResponse,
    ArtifactProvenanceResponse,
    BatchForecastResponse,
    ForecastCoverageSummaryResponse,
    ForecastRequestProvenanceResponse,
    ForecastSupportResponse,
    ModelProvenanceResponse,
    OverallMetricsResponse,
    PredictionCoverageResponse,
    RouteCoverageEntryResponse,
    RouteForecastRequest,
    RouteMetricsResponse,
    ScenarioWithForecastRequest,
    ScenarioWithForecastResponse,
    SplitLiteral,
    WindowResponse,
)
from ...schemas.optimization import ScenarioRequest
from ...services.analytics_common import (
    AnalyticsConfigurationError,
    AnalyticsDataError,
    AnalyticsValidationError,
)
from ...services.coverage import FrozenCoverage
from ...services.forecast import (
    ForecastRequestError,
    ForecastService,
    ForecastUnavailableError,
    SuccessfulForecast,
    WithheldForecast,
)
from ...services.model_evaluation import (
    ModelEvaluationError,
    ModelEvaluationNotFoundError,
    ModelEvaluationRepository,
    ModelEvaluationRequestError,
)
from ...services.model_loading import (
    EXPECTED_BUNDLE_SHA256,
    EXPECTED_CONTRACT_SHA256,
    EXPECTED_FEATURES,
    EXPECTED_MODEL_SHA256,
)
from .forecast import get_forecast_service
from .optimization import get_optimization_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["forecast-analytics"])

SplitQuery = Annotated[SplitLiteral, Query(description="Frozen evaluation split.")]
HorizonQuery = Annotated[
    int,
    Query(description="Only the validated one-day-ahead horizon is supported."),
]
LimitQuery = Annotated[int, Query(ge=1, le=500)]

FORECAST_LIMITATIONS: tuple[str, ...] = (
    "Only the validated one-day-ahead horizon is supported; no multi-day horizon is exposed.",
    "Forecasts use frozen historical ridership only; live bus telemetry is never a model input.",
    "No operational history exists after 2026-07-31; predictions are not observed ridership.",
    "Evaluation actuals are frozen held-out observations, never provisional data.",
    "Routes missing required lag observations are withheld; no value is imputed or zero-filled.",
    "Optimization integration does not model passenger response, capacity, cost, or travel time.",
)

SCENARIO_FORECAST_INTERPRETATION: tuple[str, ...] = (
    "Scenario demand and service_comparison remain observed-only Phase 6 values.",
    "The forecast field is a model prediction for the requested frozen target date.",
    "The prediction is not added to observed ridership and does not change scenario metrics.",
)


@lru_cache(maxsize=4)
def build_model_evaluation_repository(settings: Settings) -> ModelEvaluationRepository:
    """Return one process-cached repository per settings object."""
    return ModelEvaluationRepository.from_settings(settings)


def get_model_evaluation_repository(
    settings: Settings = Depends(get_settings),
) -> ModelEvaluationRepository:
    """Return hash-verified frozen evaluation evidence."""
    try:
        return build_model_evaluation_repository(settings)
    except ModelEvaluationError as exc:
        logger.warning("Forecast evaluation configuration is invalid: %s", exc)
        raise HTTPException(
            status_code=503,
            detail={
                "code": "forecast_evaluation_unavailable",
                "message": "Verified forecast evaluation evidence is unavailable",
            },
        ) from exc


def get_forecast_coverage(settings: Settings = Depends(get_settings)) -> FrozenCoverage:
    """Return the frozen serving window from the preprocessing manifest."""
    try:
        return FrozenCoverage.from_settings(settings)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        logger.warning("Forecast coverage configuration is invalid: %s", exc)
        raise HTTPException(
            status_code=503,
            detail={
                "code": "forecast_coverage_unavailable",
                "message": "Frozen forecast coverage is unavailable",
            },
        ) from exc


def _call(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Map service-layer errors to the existing structured error envelope."""
    try:
        return operation(*args, **kwargs)
    except (ForecastRequestError, ModelEvaluationRequestError, AnalyticsValidationError) as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc)},
        ) from exc
    except ModelEvaluationNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "not_found", "message": str(exc)},
        ) from exc
    except ForecastUnavailableError as exc:
        logger.warning("Forecast service is unavailable: %s", exc)
        raise HTTPException(
            status_code=503,
            detail={"code": "service_unavailable", "message": "Forecast service is unavailable"},
        ) from exc
    except (ModelEvaluationError, AnalyticsConfigurationError, AnalyticsDataError) as exc:
        logger.warning("Verified forecast or optimization evidence is unavailable: %s", exc)
        raise HTTPException(
            status_code=503,
            detail={
                "code": "forecast_evaluation_unavailable",
                "message": "Verified forecast evaluation evidence is unavailable",
            },
        ) from exc


def _window(value: Any) -> WindowResponse:
    return WindowResponse(start=value.start, end=value.end)


def _request_provenance(coverage: FrozenCoverage) -> ForecastRequestProvenanceResponse:
    return ForecastRequestProvenanceResponse(
        model_id="p2_rf_demand",
        model_sha256=EXPECTED_MODEL_SHA256,
        bundle_sha256=EXPECTED_BUNDLE_SHA256,
        contract_sha256=EXPECTED_CONTRACT_SHA256,
        feature_names=list(EXPECTED_FEATURES),
        serving_window=_window(coverage),
        limitations=list(FORECAST_LIMITATIONS),
    )


def _model_provenance(repository: ModelEvaluationRepository) -> ModelProvenanceResponse:
    snapshot = repository.snapshot
    return ModelProvenanceResponse(
        selected_model="p2_rf_demand",
        selected_policy="P2",
        contract_version="cta_v38_ml_v1",
        feature_names=list(EXPECTED_FEATURES),
        model_sha256=EXPECTED_MODEL_SHA256,
        bundle_sha256=EXPECTED_BUNDLE_SHA256,
        contract_sha256=EXPECTED_CONTRACT_SHA256,
        serving_window=_window(snapshot.serving_window),
        split_ranges={
            "matched": {
                "train": _window(snapshot.split_ranges["matched"]["train"]),
                "validation": _window(snapshot.split_ranges["matched"]["validation"]),
                "test": _window(snapshot.split_ranges["matched"]["test"]),
            },
            "demand_full": {
                "train": _window(snapshot.split_ranges["demand_full"]["train"]),
                "validation": _window(snapshot.split_ranges["demand_full"]["validation"]),
                "test": _window(snapshot.split_ranges["demand_full"]["test"]),
            },
        },
        selection_basis={
            "population": snapshot.selection_basis.population,
            "rule": snapshot.selection_basis.rule,
            "test_used_for_selection": snapshot.selection_basis.test_used_for_selection,
            "policy_selected_from_specification": (
                snapshot.selection_basis.policy_selected_from_specification
            ),
        },
        source_fingerprint={
            "actual_sha256": snapshot.source_fingerprint.actual_sha256,
            "specification_sha256": snapshot.source_fingerprint.specification_sha256,
            "matches_specification": snapshot.source_fingerprint.matches_specification,
            "mismatch_documented": snapshot.source_fingerprint.mismatch_documented,
        },
        evaluation_report_sha256=snapshot.report_sha256,
        artifacts=[
            ArtifactProvenanceResponse(
                filename=item.filename,
                sha256=item.sha256,
                rows=item.rows,
                verified=item.verified,
            )
            for item in snapshot.artifacts.values()
        ],
        limitations=list(FORECAST_LIMITATIONS),
    )


def _metric_fields(record: Any) -> dict[str, Any]:
    return {
        "target_rows": record.target_rows,
        "scored_rows": record.scored_rows,
        "withheld_rows": record.withheld_rows,
        "withheld_fraction": record.withheld_fraction,
        "abs_error_sum": record.abs_error_sum,
        "actual_sum": record.actual_sum,
        "mae": record.mae,
        "rmse": record.rmse,
        "wape_percent": record.wape_percent,
        "wape_valid": record.wape_valid,
        "wape_invalid_reason": record.wape_invalid_reason,
        "withheld_reasons": record.withheld_reasons,
    }


def _forecast_response(result: Any) -> Any:
    if isinstance(result, SuccessfulForecast):
        return ForecastSuccessResponse(
            status="ok",
            route=result.route,
            target_date=result.target_date,
            predicted_demand=result.predicted_demand,
            model_id=result.model_id,
            forecast_horizon=result.forecast_horizon,
        )
    if isinstance(result, WithheldForecast):
        return ForecastWithheldResponse(
            status="withheld",
            route=result.route,
            target_date=result.target_date,
            reason_code=result.reason_code,
            message=result.message,
        )
    raise ForecastUnavailableError("forecast service returned an unknown result type")


@router.get(
    "/forecast/support",
    response_model=ForecastSupportResponse,
    summary="Describe supported forecast date and horizon",
)
def forecast_support(
    target_date: date,
    horizon: HorizonQuery = 1,
    coverage: FrozenCoverage = Depends(get_forecast_coverage),
) -> ForecastSupportResponse:
    """Report whether a date is inside frozen one-day-ahead serving coverage."""
    if horizon != 1:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": "only horizon 1 is validated"},
        )
    supported = coverage.contains(target_date)
    return ForecastSupportResponse(
        target_date=target_date,
        horizon=horizon,
        model_id="p2_rf_demand",
        supported=supported,
        reason=None if supported else "date_outside_frozen_coverage",
        serving_window=_window(coverage),
        provenance=_request_provenance(coverage),
    )


@router.post(
    "/forecast/routes",
    response_model=BatchForecastResponse,
    summary="Forecast demand for multiple routes on one frozen date",
)
def forecast_routes(
    payload: RouteForecastRequest,
    service: ForecastService = Depends(get_forecast_service),
    coverage: FrozenCoverage = Depends(get_forecast_coverage),
) -> BatchForecastResponse:
    """Return one verified forecast or explicit withholding per requested route."""
    if payload.horizon != 1:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "validation_error",
                "message": "only horizon 1 is validated",
            },
        )
    if not coverage.contains(payload.target_date):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "validation_error",
                "message": "target_date is outside frozen forecast coverage",
            },
        )

    results = [
        _forecast_response(_call(service.forecast, route, payload.target_date))
        for route in payload.routes
    ]
    unavailable = [
        result.route for result in results if isinstance(result, ForecastWithheldResponse)
    ]
    return BatchForecastResponse(
        target_date=payload.target_date,
        horizon=payload.horizon,
        model_id="p2_rf_demand",
        results=results,
        coverage=ForecastCoverageSummaryResponse(
            requested_routes=len(results),
            successful_routes=len(results) - len(unavailable),
            withheld_routes=len(unavailable),
            unavailable_routes=unavailable,
        ),
        provenance=_request_provenance(coverage),
    )


@router.get(
    "/forecast/model/provenance",
    response_model=ModelProvenanceResponse,
    summary="Frozen forecasting model and evaluation provenance",
)
def model_provenance(
    repository: ModelEvaluationRepository = Depends(get_model_evaluation_repository),
) -> ModelProvenanceResponse:
    """Return verified artifact hashes, split ranges, and model limitations."""
    return _call(_model_provenance, repository)


@router.get(
    "/forecast/model/metrics",
    response_model=OverallMetricsResponse,
    summary="Reported overall model metrics for one frozen split",
)
def overall_metrics(
    split: SplitQuery,
    repository: ModelEvaluationRepository = Depends(get_model_evaluation_repository),
) -> OverallMetricsResponse:
    """Return MAE, RMSE, and WAPE exactly as reported for the selected model."""
    record = _call(repository.overall, split)
    return OverallMetricsResponse(
        split=record.split,
        model_id="p2_rf_demand",
        policy=record.policy,
        family=record.family or "rf_demand",
        provenance=_model_provenance(repository),
        **_metric_fields(record),
    )


@router.get(
    "/forecast/model/routes/{route}",
    response_model=RouteMetricsResponse,
    summary="Reported route-level model performance for one frozen split",
)
def route_metrics(
    route: str,
    split: SplitQuery,
    repository: ModelEvaluationRepository = Depends(get_model_evaluation_repository),
) -> RouteMetricsResponse:
    """Return one route's reported metrics and coverage from frozen results."""
    record = _call(repository.route_metric, split, route)
    return RouteMetricsResponse(
        route=record.route or route,
        split=record.split,
        model_id="p2_rf_demand",
        availability=record.availability,
        provenance=_model_provenance(repository),
        **_metric_fields(record),
    )


@router.get(
    "/forecast/model/coverage",
    response_model=PredictionCoverageResponse,
    summary="Reported route-level prediction coverage and withholding",
)
def prediction_coverage(
    split: SplitQuery,
    repository: ModelEvaluationRepository = Depends(get_model_evaluation_repository),
) -> PredictionCoverageResponse:
    """Return every route's frozen scored and withheld row counts for one split."""
    records = _call(repository.coverage, split)
    entries = [
        RouteCoverageEntryResponse(
            route=item.route,
            target_rows=item.target_rows,
            scored_rows=item.scored_rows,
            withheld_rows=item.withheld_rows,
            withheld_fraction=item.withheld_fraction,
            withheld_reasons=item.withheld_reasons,
            availability=item.availability,
        )
        for item in records
    ]
    return PredictionCoverageResponse(
        split=split,
        model_id="p2_rf_demand",
        target_routes=len(entries),
        complete_routes=sum(1 for item in entries if item.availability == "complete"),
        partial_routes=sum(1 for item in entries if item.availability == "partial"),
        unavailable_routes=sum(1 for item in entries if item.availability == "unavailable"),
        routes=entries,
        provenance=_model_provenance(repository),
    )


@router.get(
    "/forecast/model/actual-vs-predicted",
    response_model=ActualPredictedResponse,
    summary="Frozen actual versus predicted route-day rows",
)
def actual_vs_predicted(
    split: SplitQuery,
    route: str,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: LimitQuery = 100,
    repository: ModelEvaluationRepository = Depends(get_model_evaluation_repository),
) -> ActualPredictedResponse:
    """Return selected-method evaluation rows, including explicit withholding."""
    rows, total, truncated = _call(
        repository.predictions,
        split=split,
        route=route,
        start=start_date,
        end=end_date,
        limit=limit,
    )
    entries = [
        ActualPredictedRowResponse(
            date=item.day,
            actual_rides=item.actual_rides,
            predicted_demand=item.predicted_demand,
            eligible=item.eligible,
            withhold_reason=item.withhold_reason,
        )
        for item in rows
    ]
    return ActualPredictedResponse(
        split=split,
        route=rows[0].route,
        window=WindowResponse(start=rows[0].day, end=rows[-1].day),
        rows=entries,
        row_count=len(entries),
        total_matching_rows=total,
        truncated=truncated,
        provenance=_model_provenance(repository),
    )


@router.post(
    "/optimization/scenarios/with-forecast",
    response_model=ScenarioWithForecastResponse,
    summary="Optimization scenario with a separately labelled forecast",
)
def scenario_with_forecast(
    payload: ScenarioWithForecastRequest,
    optimization: Any = Depends(get_optimization_service),
    forecast: ForecastService = Depends(get_forecast_service),
    coverage: FrozenCoverage = Depends(get_forecast_coverage),
) -> ScenarioWithForecastResponse:
    """Keep observed scenario evidence separate from a new model prediction."""
    if not coverage.contains(payload.forecast_date):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "validation_error",
                "message": "forecast_date is outside frozen forecast coverage",
            },
        )
    base = ScenarioRequest.model_validate(
        payload.model_dump(exclude={"forecast_date", "horizon"})
    )
    scenario = _call(optimization.scenario, base)
    outcome = _call(forecast.forecast, payload.route, payload.forecast_date)
    return ScenarioWithForecastResponse(
        scenario=scenario,
        forecast=_forecast_response(outcome),
        prediction_role="forecast_prediction_not_observed_ridership",
        interpretation=list(SCENARIO_FORECAST_INTERPRETATION),
    )
