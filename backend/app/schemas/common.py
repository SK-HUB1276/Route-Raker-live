"""Reusable response schemas and shared model helpers for RouteRanker."""
from __future__ import annotations

from typing import Any, Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class HealthResponse(BaseModel):
    """Liveness response for the v1 API. No artifact or dataset access is performed."""

    status: Literal["ok"]
    service: str
    version: str


class ReadinessResponse(BaseModel):
    """Foundation readiness response."""

    status: Literal["ready"]
    service: str
    version: str
    checks: dict[str, bool]


class ErrorResponse(BaseModel):
    """Standard structured API error envelope."""

    detail: str | list[dict[str, Any]] | dict[str, Any]
    code: str


class PaginatedResponse(BaseModel, Generic[T]):
    """Standardized API pagination response envelope (legacy compatibility)."""

    total: int = 0
    page: int = 1
    page_size: int = 50
    total_pages: int = 1
    has_next: bool = False
    has_prev: bool = False
    items: list[Any] = []


class StatusResponse(BaseModel):
    """Data processing status response (legacy compatibility)."""

    status: str
    message: str
    last_processed_at: Optional[str] = None
    quality_score: Optional[float] = None
    raw_files_found: int = 0
    processed_tables: list[str] = []

__all__ = [
    "BaseModel",
    "ConfigDict",
    "Field",
    "HealthResponse",
    "ReadinessResponse",
    "ErrorResponse",
    "PaginatedResponse",
    "StatusResponse",
]
