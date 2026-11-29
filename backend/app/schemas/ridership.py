"""Response schemas for the live daily ridership endpoint."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RidershipRecordResponse(BaseModel):
    """A validated route-wise daily ridership observation."""

    model_config = ConfigDict(extra="forbid")

    route: str
    date: date
    daytype: Literal["W", "A", "U"]
    rides: float = Field(ge=0)


class RidershipFreshnessResponse(BaseModel):
    """Freshness metadata computed against the current America/Chicago service date."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["fresh", "stale", "unknown"]
    age_days: int | None
    threshold_days: int
    as_of: date
    source_updated_at: datetime | None


class RidershipLatestResponse(BaseModel):
    """Latest available daily ridership snapshot from the live source."""

    model_config = ConfigDict(extra="forbid")

    source: str
    status: Literal["ok", "empty"]
    fetched_at: datetime
    latest_service_date: date | None
    records: list[RidershipRecordResponse]
    record_count: int
    freshness: RidershipFreshnessResponse

    @model_validator(mode="after")
    def validate_record_count(self) -> "RidershipLatestResponse":
        if self.record_count != len(self.records):
            raise ValueError("record_count must match the number of records")
        if self.status == "empty" and (self.records or self.latest_service_date is not None):
            raise ValueError("an empty snapshot must not contain records or a service date")
        if self.status == "ok" and (not self.records or self.latest_service_date is None):
            raise ValueError("an ok snapshot must contain records and a service date")
        return self
