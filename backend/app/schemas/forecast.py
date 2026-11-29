"""Request and response schemas for the one-day-ahead forecast endpoint."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..services.history import normalize_route


class ForecastRequest(BaseModel):
    """Minimal forecast request. No optional parameters are supported."""

    model_config = ConfigDict(extra="forbid")

    route: str = Field(min_length=1)
    target_date: date

    @field_validator("route")
    @classmethod
    def normalize_route_identifier(cls, value: str) -> str:
        """Apply the same whitespace normalization used by Phase 3."""
        return normalize_route(value)


class ForecastSuccessResponse(BaseModel):
    """Successful one-day-ahead demand forecast."""

    status: Literal["ok"]
    route: str
    target_date: date
    predicted_demand: float
    model_id: Literal["p2_rf_demand"]
    forecast_horizon: Literal[1]


class ForecastWithheldResponse(BaseModel):
    """Structured withholding outcome with an exact Phase 3 reason code."""

    status: Literal["withheld"]
    route: str
    target_date: date
    reason_code: str
    message: str


ForecastResponse = Annotated[
    ForecastSuccessResponse | ForecastWithheldResponse,
    Field(discriminator="status"),
]
