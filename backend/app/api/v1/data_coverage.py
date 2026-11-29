"""Unified Data & Coverage endpoint for CTA datasets and frozen artifacts."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException

from ...core.config import Settings, get_settings
from ...schemas.data_coverage import DataCoverageResponse
from ...services.analytics_common import (
    AnalyticsConfigurationError,
    AnalyticsDataError,
)
from ...services.analytics_service import AnalyticsService
from ...services.data_coverage_service import DataCoverageService

from .analytics import get_analytics_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["data-coverage"])


@lru_cache(maxsize=4)
def build_data_coverage_service(
    settings: Settings, analytics: AnalyticsService
) -> DataCoverageService:
    """Return one process-cached coverage service per dependency pair."""
    return DataCoverageService(settings, analytics)


def get_data_coverage_service(
    settings: Settings = Depends(get_settings),
    analytics: AnalyticsService = Depends(get_analytics_service),
) -> DataCoverageService:
    """Return the read-only unified coverage service."""
    return build_data_coverage_service(settings, analytics)


def _call(operation: Callable[[], Any]) -> Any:
    try:
        return operation()
    except AnalyticsConfigurationError as exc:
        logger.warning("Data coverage configuration is invalid")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_configuration_error",
                "message": "Historical analytics configuration is invalid",
            },
        ) from exc
    except AnalyticsDataError as exc:
        logger.warning("Data coverage source is unavailable")
        raise HTTPException(
            status_code=503,
            detail={
                "code": "analytics_data_unavailable",
                "message": "Historical ridership data is unavailable",
            },
        ) from exc


@router.get(
    "/data-coverage",
    response_model=DataCoverageResponse,
    summary="Unified CTA dataset, coverage, quality, and artifact inventory",
)
def data_coverage(
    service: DataCoverageService = Depends(get_data_coverage_service),
) -> DataCoverageResponse:
    """Report frozen and provisional coverage without altering either scope."""
    return _call(service.report)
