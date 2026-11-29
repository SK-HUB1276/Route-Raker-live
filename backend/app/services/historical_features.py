"""P2 historical feature generation for future one-day-ahead demand requests.

This module performs validation and feature construction only. It never loads
the ML model, produces predictions, trains, or imputes target values.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from types import MappingProxyType
from typing import Any, Literal, Mapping

from ..core.config import Settings
from .contract import FeatureContract
from .coverage import FrozenCoverage
from .history import CtaHistoryRepository, normalize_route
from .routes import KnownRouteCatalog

ALL_LAGS = (1, 7, 14, 21, 28)
REQUIRED_OTHER_LAGS = (1, 7, 14, 21)
DONOR_LAGS = (7, 14, 21)
SEASONAL_LAGS = (7, 14, 21, 28)

LAG_KEYS = {
    1: "lag_1d_boardings",
    7: "lag_7d_boardings",
    14: "lag_14d_boardings",
    21: "lag_21d_boardings",
    28: "lag_28d_boardings",
}

UNSUPPORTED_ROUTE = "unsupported_route"
NO_DONOR_REASON = "lag_28d_boardings_no_donor"

FeatureValue = str | int | float


def _coerce_target_date(value: date | str) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("target date must be an ISO date string or datetime.date")


@dataclass(frozen=True)
class FeatureResult:
    """Outcome of a feature-generation request.

    ``features`` contains only the 12 approved model-input fields. Route and
    target date are metadata outside the model input.
    """

    status: Literal["ok", "withheld"]
    route: str
    target_date: date
    features: Mapping[str, FeatureValue] | None = None
    withhold_reason: str | None = None

    @classmethod
    def ok(cls, route: str, target_date: date, features: Mapping[str, FeatureValue]) -> "FeatureResult":
        return cls(
            status="ok",
            route=route,
            target_date=target_date,
            features=MappingProxyType(dict(features)),
        )

    @classmethod
    def withheld(cls, route: str, target_date: date, reason: str) -> "FeatureResult":
        return cls(status="withheld", route=route, target_date=target_date, withhold_reason=reason)

    @property
    def is_withheld(self) -> bool:
        return self.status == "withheld"


@dataclass(frozen=True)
class HistoricalFeatureService:
    """Generate validated P2 feature rows from exact frozen history lookups."""

    contract: FeatureContract
    coverage: FrozenCoverage
    known_routes: KnownRouteCatalog
    history: CtaHistoryRepository

    @classmethod
    def from_settings(cls, settings: Settings) -> "HistoricalFeatureService":
        return cls(
            contract=FeatureContract.from_settings(settings),
            coverage=FrozenCoverage.from_settings(settings),
            known_routes=KnownRouteCatalog.from_settings(settings),
            history=CtaHistoryRepository.from_settings(settings),
        )

    def generate(self, route: str, target_date: date | str) -> FeatureResult:
        """Build one P2 feature row or explicitly withhold the request."""
        route_value = normalize_route(route)
        target = _coerce_target_date(target_date)

        if not self.coverage.contains(target):
            raise ValueError("target date is outside frozen coverage")

        if not self.known_routes.supports(route_value):
            return FeatureResult.withheld(route_value, target, UNSUPPORTED_ROUTE)

        lag_dates = {lag: target - timedelta(days=lag) for lag in ALL_LAGS}
        if any(lag_date >= target for lag_date in lag_dates.values()):
            raise RuntimeError("one-day cutoff violation: lag date is not before target date")

        original_lags: dict[int, float | None] = {
            lag: self.history.get(route_value, lag_dates[lag]) for lag in ALL_LAGS
        }

        reasons = [
            LAG_KEYS[lag]
            for lag in REQUIRED_OTHER_LAGS
            if original_lags[lag] is None
        ]

        original_28_present = original_lags[28] is not None
        donors = [
            original_lags[lag]
            for lag in DONOR_LAGS
            if original_lags[lag] is not None
        ]
        if not original_28_present and not donors:
            reasons.append(NO_DONOR_REASON)

        if reasons:
            return FeatureResult.withheld(route_value, target, ", ".join(reasons))

        # Seasonal fields are derived from original lags before any P2 fill.
        seasonal_values = [
            original_lags[lag]
            for lag in SEASONAL_LAGS
            if original_lags[lag] is not None
        ]
        seasonal_count = len(seasonal_values)
        seasonal_mean = sum(seasonal_values) / seasonal_count

        lag_28_value = original_lags[28] if original_28_present else sum(donors) / len(donors)

        features: dict[str, Any] = {
            "route": route_value,
            "day_of_week": target.weekday(),
            "month": target.month,
            "is_weekend": int(target.weekday() >= 5),
            "lag_1d_boardings": float(original_lags[1]),
            "lag_7d_boardings": float(original_lags[7]),
            "lag_14d_boardings": float(original_lags[14]),
            "lag_21d_boardings": float(original_lags[21]),
            "lag_28d_boardings": float(lag_28_value),
            "seasonal_lag_observations": seasonal_count,
            "past_four_same_weekdays_mean": float(seasonal_mean),
            "lag_28_available": int(original_28_present),
        }

        self.contract.validate_row(features)
        return FeatureResult.ok(route_value, target, features)
