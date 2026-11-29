"""Health endpoints for the RouteRanker API foundation."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ...core.config import Settings, get_settings
from ...schemas.common import HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
def liveness(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Return a minimal liveness response without loading ML or CTA data."""
    return HealthResponse(
        status="ok",
        service=settings.service_name,
        version=settings.version,
    )


@router.get("/health/ready", response_model=ReadinessResponse, summary="Foundation readiness check")
def readiness(settings: Settings = Depends(get_settings)) -> ReadinessResponse:
    """Check that foundation configuration and local application directories are valid."""
    checks = settings.validate_foundation()
    if not all(checks.values()):
        raise HTTPException(status_code=503, detail="Application foundation is not ready")

    return ReadinessResponse(
        status="ready",
        service=settings.service_name,
        version=settings.version,
        checks=checks,
    )
