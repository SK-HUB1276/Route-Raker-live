"""Pipeline and architecture diagnostics endpoints."""

from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends

from ...core.config import Settings, get_settings
from ...schemas.system import SystemPipelineResponse
from ...services.system_service import SystemPipelineService

router = APIRouter(tags=["system"])


@lru_cache(maxsize=4)
def build_system_pipeline_service(settings: Settings) -> SystemPipelineService:
    """Return one process-cached diagnostics service per settings object."""
    return SystemPipelineService(settings)


def get_system_pipeline_service(
    settings: Settings = Depends(get_settings),
) -> SystemPipelineService:
    """Return non-secret pipeline and architecture diagnostics."""
    return build_system_pipeline_service(settings)


@router.get(
    "/system/pipeline",
    response_model=SystemPipelineResponse,
    summary="Pipeline, architecture, lineage, and operational diagnostics",
)
def system_pipeline(
    service: SystemPipelineService = Depends(get_system_pipeline_service),
) -> SystemPipelineResponse:
    """Report how the backend is wired and which dependencies are present."""
    return service.report()
