"""Shared policies for read-only historical CTA ridership analytics.

This module contains no dataset I/O. It defines the dataset/metric vocabulary,
validation errors, and small helpers shared by the analytics repository,
metrics, service, and API layers.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from typing import Final, Literal, Sequence

from .history import normalize_route

DATASET_SOURCES: Final[dict[str, str]] = {
    "frozen_raw": "cta_ridership_raw:frozen",
    "p2_features": "cta_ridership_p2:frozen",
    "provisional_raw": "cta_ridership_raw:provisional",
}

METRIC_DEFINITIONS: Final[dict[str, str]] = {
    "total_rides": "Sum of observed daily route rides in the selected window.",
    "avg_daily_rides": "Sum of observed daily route rides divided by observed route-days.",
}

LIMITATIONS: Final[tuple[str, ...]] = (
    "Daily passenger ridership only; no hourly ridership data is available.",
    "Missing observations are never imputed, interpolated, or zero-filled.",
    "CTA Bus Tracker vehicle and prediction telemetry is never used as ridership.",
)

DAYTYPE_VALUES: Final[frozenset[str]] = frozenset({"W", "A", "U"})
DIRECTION_EPSILON: Final[float] = 1e-9

DatasetLiteral = Literal["frozen_raw", "p2_features", "provisional_raw"]
MetricLiteral = Literal["total_rides", "avg_daily_rides"]
DirectionLiteral = Literal["asc", "desc"]
ExpectedRoutesLiteral = Literal["known_catalog", "observed"]
SeriesGranularityLiteral = Literal["day", "week", "month"]
PeakGranularityLiteral = Literal["day_of_week", "week", "month", "weekday_weekend"]


class AnalyticsDataset(str, Enum):
    """Allowed historical ridership dataset scopes."""

    FROZEN_RAW = "frozen_raw"
    P2_FEATURES = "p2_features"
    PROVISIONAL_RAW = "provisional_raw"


class AnalyticsMetric(str, Enum):
    """Allowed descriptive ridership metrics."""

    TOTAL_RIDES = "total_rides"
    AVG_DAILY_RIDES = "avg_daily_rides"


class AnalyticsError(Exception):
    """Base class for analytics-layer failures."""


class AnalyticsValidationError(AnalyticsError):
    """Raised when a query is invalid or exceeds a documented bound."""


class AnalyticsConfigurationError(AnalyticsError):
    """Raised when required read-only settings are missing or invalid."""


class AnalyticsDataError(AnalyticsError):
    """Raised when an approved source cannot be read or fails validation."""


def utc_today() -> date:
    """Return the current UTC date; patchable in deterministic tests."""
    return datetime.now(timezone.utc).date()


def parse_dataset(value: str | AnalyticsDataset | None) -> AnalyticsDataset:
    """Normalize a dataset value while rejecting unknown scopes."""
    if value is None:
        return AnalyticsDataset.FROZEN_RAW
    if isinstance(value, AnalyticsDataset):
        return value
    try:
        return AnalyticsDataset(value)
    except ValueError as exc:
        allowed = ", ".join(item.value for item in AnalyticsDataset)
        raise AnalyticsValidationError(f"dataset must be one of: {allowed}") from exc


def parse_metric(value: str | AnalyticsMetric | None) -> AnalyticsMetric:
    """Normalize a metric value while rejecting unknown metrics."""
    if value is None:
        return AnalyticsMetric.AVG_DAILY_RIDES
    if isinstance(value, AnalyticsMetric):
        return value
    try:
        return AnalyticsMetric(value)
    except ValueError as exc:
        allowed = ", ".join(item.value for item in AnalyticsMetric)
        raise AnalyticsValidationError(f"metric must be one of: {allowed}") from exc


def normalize_routes(
    routes: Sequence[str] | None,
    *,
    max_routes: int,
) -> tuple[str, ...]:
    """Trim, deduplicate, and bound route identifiers."""
    if not routes:
        return ()
    normalized: list[str] = []
    for raw in routes:
        try:
            route = normalize_route(raw)
        except ValueError as exc:
            raise AnalyticsValidationError(str(exc)) from exc
        if route not in normalized:
            normalized.append(route)
    if len(normalized) > max_routes:
        raise AnalyticsValidationError(
            f"routes may contain at most {max_routes} distinct identifiers"
        )
    return tuple(normalized)


def validate_window(
    start_date: date | None,
    end_date: date | None,
    *,
    default_start: date,
    default_end: date,
) -> tuple[date, date]:
    """Resolve inclusive query dates and reject inverted windows."""
    start = start_date or default_start
    end = end_date or default_end
    if start > end:
        raise AnalyticsValidationError("start_date must be on or before end_date")
    return start, end


def freshness_status(
    *,
    latest_service_date: date | None,
    threshold_days: int,
    today: date | None = None,
) -> tuple[Literal["fresh", "stale", "unknown"], int | None]:
    """Compute service-date freshness using existing ridership semantics."""
    as_of = today or utc_today()
    if latest_service_date is None:
        return "unknown", None
    age_days = (as_of - latest_service_date).days
    if age_days < 0:
        return "unknown", None
    if age_days <= threshold_days:
        return "fresh", age_days
    return "stale", age_days
