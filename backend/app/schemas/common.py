"""Reusable response schemas for the RouteRanker API foundation."""

from __future__ import annotations

from typing import Any, Generic, List, Literal, Optional, TypeVar

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Liveness response. No artifact or dataset access is performed."""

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


# Compatibility exports retained for the legacy GTFS schema modules. These do
# not alter the v1 foundation schemas above.
T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    """Standardized API pagination response envelope."""

    total: int = 0
    page: int = 1
    page_size: int = 50
    total_pages: int = 1
    has_next: bool = False
    has_prev: bool = False
    items: List[T] = []

    def __init__(
        self,
        items: Optional[List[T]] = None,
        total: int = 0,
        page: int = 1,
        page_size: int = 50,
        **kwargs: Any,
    ) -> None:
        items = items or []
        total_pages = max(1, (total + page_size - 1) // max(1, page_size)) if total > 0 else 1
        has_next = page < total_pages
        has_prev = page > 1
        super().__init__(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=has_next,
            has_prev=has_prev,
            **kwargs,
        )


class StatusResponse(BaseModel):
    """Legacy data processing status response."""

    status: str
    message: str
    last_processed_at: Optional[str] = None
    quality_score: Optional[float] = None
    raw_files_found: int = 0
    processed_tables: List[str] = []
