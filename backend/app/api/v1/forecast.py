"""Forecast endpoint for the frozen one-day-ahead demand model."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from ...core.config import Settings, get_settings
from ...schemas.forecast import (
    ForecastRequest,
    ForecastResponse,
    ForecastSuccessResponse,
    ForecastWithheldResponse,
)
from ...services.forecast import (
    ForecastRequestError,
    ForecastService,
    ForecastUnavailableError,
    SuccessfulForecast,
    WithheldForecast,
    get_forecast_context,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["forecast"])


def get_forecast_service(settings: Settings = Depends(get_settings)) -> ForecastService:
    """Build or reuse the cached verified forecast service for this process."""
    try:
        return ForecastService(get_forecast_context(settings))
    except ForecastUnavailableError as exc:
        logger.exception("Forecast service initialization failed")
        raise HTTPException(
            status_code=503, detail="Forecast service is unavailable"
        ) from exc


@router.post(
    "/forecast",
    response_model=ForecastResponse,
    summary="One-day-ahead demand forecast",
)
def forecast(
    request: ForecastRequest,
    service: ForecastService = Depends(get_forecast_service),
) -> ForecastSuccessResponse | ForecastWithheldResponse:
    """Return a scored forecast or a structured Phase 3 withholding result."""
    try:
        result = service.forecast(request.route, request.target_date)
    except ForecastRequestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ForecastUnavailableError as exc:
        logger.exception("Forecast prediction failed")
        raise HTTPException(
            status_code=503, detail="Forecast service is unavailable"
        ) from exc

    if isinstance(result, WithheldForecast):
        return ForecastWithheldResponse(
            status="withheld",
            route=result.route,
            target_date=result.target_date,
            reason_code=result.reason_code,
            message=result.message,
        )
    if not isinstance(result, SuccessfulForecast):
        logger.error("Unexpected forecast result type: %s", type(result).__name__)
        raise HTTPException(status_code=503, detail="Forecast service is unavailable")
    return ForecastSuccessResponse(
        status="ok",
        route=result.route,
        target_date=result.target_date,
        predicted_demand=result.predicted_demand,
        model_id=result.model_id,
        forecast_horizon=result.forecast_horizon,
    )
