"""Versioned endpoints for historical CTA ridership replay.

These endpoints add playback control over Phase 3 daily ridership analytics.
They never expose bus GPS, hourly ridership, or synthesized passenger counts.
"""

from __future__ import annotations

import logging
from datetime import date
from functools import lru_cache
from typing import Annotated, Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Query

from ...core.config import Settings, get_settings
from ...schemas.replay import (
    ReplayComparisonRequest,
    ReplayComparisonResponse,
    ReplayControlRequest,
    ReplayFrameResponse,
    ReplaySessionCreateRequest,
    ReplaySessionStateResponse,
    ReplayStatisticsResponse,
)
from ...services.analytics_common import (
    AnalyticsConfigurationError,
    AnalyticsDataError,
    AnalyticsValidationError,
)
from ...services.analytics_service import AnalyticsService
from ...services.replay_service import (
    ReplayService,
    ReplaySessionNotFoundError,
)

from .analytics import get_analytics_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["replay"])

SessionId = str
SelectedDateQuery = Annotated[
    date | None,
    Query(description="Inclusive ISO date to read; defaults to the current playback date."),
]


@lru_cache(maxsize=4)
def build_replay_service(settings: Settings, analytics: AnalyticsService) -> ReplayService:
    """Return one process-cached replay service per settings/analytics pair."""
    return ReplayService(settings, analytics)


def get_replay_service(
    settings: Settings = Depends(get_settings),
    analytics: AnalyticsService = Depends(get_analytics_service),
) -> ReplayService:
    """Return the process-cached replay service."""
    try:
        return build_replay_service(settings, analytics)
    except AnalyticsValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc)},
        ) from exc


def _call(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Map replay-layer errors to the existing structured error envelope."""
    try:
        return operation(*args, **kwargs)
    except AnalyticsValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "validation_error", "message": str(exc)},
        ) from exc
    except ReplaySessionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "replay_session_not_found", "message": str(exc)},
        ) from exc
    except AnalyticsConfigurationError as exc:
        logger.warning("Historical replay configuration is invalid")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_configuration_error",
                "message": "Historical replay configuration is invalid",
            },
        ) from exc
    except AnalyticsDataError as exc:
        logger.warning("Historical ridership data is unavailable for replay")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_data_unavailable",
                "message": "Historical ridership data is unavailable",
            },
        ) from exc


@router.post(
    "/replay/sessions",
    response_model=ReplaySessionStateResponse,
    summary="Create a historical replay session",
)
def create_session(
    payload: ReplaySessionCreateRequest,
    service: ReplayService = Depends(get_replay_service),
) -> ReplaySessionStateResponse:
    """Create a bounded, process-local session over real daily ridership."""
    return _call(service.create_session, payload)


@router.get(
    "/replay/sessions/{session_id}",
    response_model=ReplaySessionStateResponse,
    summary="Retrieve replay session state",
)
def get_session_state(
    session_id: SessionId,
    service: ReplayService = Depends(get_replay_service),
) -> ReplaySessionStateResponse:
    """Return playback status, position, speed, coverage, and provenance."""
    return _call(service.state, session_id)


@router.post(
    "/replay/sessions/{session_id}/control",
    response_model=ReplaySessionStateResponse,
    summary="Control replay playback",
)
def control_session(
    session_id: SessionId,
    payload: ReplayControlRequest,
    service: ReplayService = Depends(get_replay_service),
) -> ReplaySessionStateResponse:
    """Start, pause, resume, reset, seek, change speed, or advance playback."""
    return _call(service.control, session_id, payload)


@router.get(
    "/replay/sessions/{session_id}/data",
    response_model=ReplayFrameResponse,
    summary="Read replay data for one date",
)
def get_replay_data(
    session_id: SessionId,
    selected_date: SelectedDateQuery = None,
    service: ReplayService = Depends(get_replay_service),
) -> ReplayFrameResponse:
    """Return observed daily route rides and network totals for one date."""
    return _call(service.frame, session_id, selected_date)


@router.get(
    "/replay/sessions/{session_id}/statistics",
    response_model=ReplayStatisticsResponse,
    summary="Historical route and network replay statistics",
)
def get_replay_statistics(
    session_id: SessionId,
    service: ReplayService = Depends(get_replay_service),
) -> ReplayStatisticsResponse:
    """Return route and network statistics over the whole session window."""
    return _call(service.statistics, session_id)


@router.post(
    "/replay/compare",
    response_model=ReplayComparisonResponse,
    summary="Compare historical replay periods",
)
def compare_periods(
    payload: ReplayComparisonRequest,
    service: ReplayService = Depends(get_replay_service),
) -> ReplayComparisonResponse:
    """Compare aligned route series and network totals for two real windows."""
    return _call(service.compare, payload)
