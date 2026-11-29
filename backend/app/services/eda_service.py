"""Exploratory data analysis over observed CTA daily ridership only.

This service composes the already verified :class:`AnalyticsService` operations.
It never opens frozen files directly, never uses live vehicle telemetry, and
never imputes, interpolates, or synthesizes an observation.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from itertools import combinations
from math import sqrt
from typing import Any, Iterable, Sequence

from ..core.config import Settings
from ..schemas.analytics import AnalyticsMetaResponse, RouteSummaryResponse, TemporalPointResponse
from ..schemas.eda import (
    DescriptiveStatResponse,
    DistributionBinResponse,
    EdaAnomaliesResponse,
    EdaAnomalyResponse,
    EdaCorrelationResponse,
    EdaCorrelationsResponse,
    EdaFindingResponse,
    EdaSummaryResponse,
    EdaTrendsResponse,
    RoutePatternResponse,
    WindowResponse,
)
from ..services.analytics_common import (
    AnalyticsDataset,
    AnalyticsValidationError,
    DatasetLiteral,
    MetricLiteral,
    SeriesGranularityLiteral,
)
from .analytics_service import AnalyticsService

DEFAULT_EDA_WINDOW_DAYS = 365
MAX_DISTRIBUTION_BINS = 10
DEFAULT_ROUTE_PATTERN_LIMIT = 20
DEFAULT_CORRELATION_ROUTES = 8
DEFAULT_MIN_CORRELATION_OBSERVATIONS = 30
DEFAULT_ANOMALY_LIMIT = 50

EDA_LIMITATIONS: tuple[str, ...] = (
    "All statistics use observed daily CTA route ridership only.",
    "Missing route-days are excluded, never imputed, interpolated, or zero-filled.",
    "Bus Tracker vehicle and prediction telemetry is never treated as ridership.",
    "No hourly ridership is available; calendar buckets are day, week, and month.",
    "Correlation describes co-movement only and does not imply causation or service quality.",
    "Provisional observations after the frozen window are kept separate from frozen evidence.",
)


def _percentile(values: Sequence[float], fraction: float) -> float | None:
    """Linearly interpolated percentile over a sorted, non-empty numeric sequence."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _describe(field: str, values: Sequence[float]) -> DescriptiveStatResponse:
    count = len(values)
    if count == 0:
        return DescriptiveStatResponse(field=field, count=0)
    mean_value = sum(values) / count
    variance = sum((value - mean_value) ** 2 for value in values) / count
    return DescriptiveStatResponse(
        field=field,
        count=count,
        min=min(values),
        max=max(values),
        mean=mean_value,
        median=_percentile(values, 0.5),
        std_dev=sqrt(variance),
        p25=_percentile(values, 0.25),
        p75=_percentile(values, 0.75),
        total=sum(values),
    )


def _distribution(values: Sequence[float]) -> list[DistributionBinResponse]:
    if not values:
        return []
    low, high = min(values), max(values)
    if low == high:
        return [
            DistributionBinResponse(bin_start=low, bin_end=high, route_count=len(values))
        ]
    width = (high - low) / MAX_DISTRIBUTION_BINS
    bins = [0] * MAX_DISTRIBUTION_BINS
    for value in values:
        index = min(MAX_DISTRIBUTION_BINS - 1, int((value - low) / width))
        bins[index] += 1
    return [
        DistributionBinResponse(
            bin_start=low + index * width,
            bin_end=low + (index + 1) * width,
            route_count=count,
        )
        for index, count in enumerate(bins)
    ]


def _highest_average_route(
    patterns: Sequence[RoutePatternResponse],
) -> RoutePatternResponse | None:
    """Return the observed leader with a stable route-ID tie-break."""
    return min(
        patterns,
        key=lambda item: (-item.avg_daily_rides, item.route),
        default=None,
    )


def _pearson(pairs: Sequence[tuple[float, float]]) -> tuple[float | None, str]:
    if len(pairs) < 2:
        return None, "insufficient_samples"
    xs = [pair[0] for pair in pairs]
    ys = [pair[1] for pair in pairs]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    covariance = sum((x - mean_x) * (y - mean_y) for x, y in pairs)
    spread_x = sum((x - mean_x) ** 2 for x in xs)
    spread_y = sum((y - mean_y) ** 2 for y in ys)
    if spread_x == 0.0 or spread_y == 0.0:
        return None, "zero_variance"
    value = covariance / sqrt(spread_x * spread_y)
    return max(-1.0, min(1.0, value)), "computed"


class EdaService:
    """Derive transparent EDA values from the bounded analytics service."""

    def __init__(self, settings: Settings, analytics: AnalyticsService) -> None:
        self._settings = settings
        self._analytics = analytics

    def _effective_window(
        self,
        meta: AnalyticsMetaResponse,
        start_date: date | None,
        end_date: date | None,
    ) -> tuple[date, date]:
        if start_date is not None and end_date is not None:
            return start_date, end_date
        if start_date is not None:
            return start_date, meta.coverage_end
        if end_date is not None:
            return meta.coverage_start, end_date
        start = max(
            meta.coverage_start,
            meta.coverage_end - timedelta(days=DEFAULT_EDA_WINDOW_DAYS - 1),
        )
        return start, meta.coverage_end

    def _resolve_window(
        self,
        dataset: DatasetLiteral | AnalyticsDataset,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
    ) -> tuple[date, date, list[RouteSummaryResponse], AnalyticsMetaResponse]:
        probe = self._analytics.routes(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            routes=routes,
            min_observation_days=1,
        )
        start, end = self._effective_window(probe.meta, start_date, end_date)
        if (start, end) == (probe.meta.coverage_start, probe.meta.coverage_end):
            return start, end, list(probe.routes), probe.meta
        resolved = self._analytics.routes(
            dataset=dataset,
            start_date=start,
            end_date=end,
            routes=routes,
            min_observation_days=1,
        )
        return start, end, list(resolved.routes), resolved.meta

    def _bounded_routes(self, routes: Sequence[str], start: date, end: date) -> list[str]:
        days = max(1, (end - start).days + 1)
        point_cap = max(1, self._settings.analytics_max_points // days)
        limit = min(len(routes), point_cap, self._settings.analytics_max_routes)
        return list(routes[:limit])

    def _daily_by_route(
        self,
        dataset: DatasetLiteral | AnalyticsDataset,
        start: date,
        end: date,
        routes: Sequence[str],
    ) -> dict[str, list[TemporalPointResponse]]:
        if not routes:
            return {}
        response = self._analytics.temporal_series(
            dataset=dataset,
            start_date=start,
            end_date=end,
            routes=routes,
            granularity="day",
            metric="avg_daily_rides",
        )
        grouped: dict[str, list[TemporalPointResponse]] = defaultdict(list)
        for point in response.series:
            if point.route is not None:
                grouped[point.route].append(point)
        return dict(grouped)

    def _top_routes(
        self, summaries: Sequence[RouteSummaryResponse], limit: int
    ) -> list[str]:
        ordered = sorted(summaries, key=lambda item: (-item.total_rides, item.route))
        return [item.route for item in ordered[:limit]]

    def summary(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        route_limit: int,
    ) -> EdaSummaryResponse:
        start, end, summaries, meta = self._resolve_window(
            dataset, start_date, end_date, routes
        )
        selected = self._bounded_routes(self._top_routes(summaries, route_limit), start, end)
        daily = self._daily_by_route(dataset, start, end, selected)
        daily_points = [point for points in daily.values() for point in points]
        daily_values = [point.rides for point in daily_points]
        avg_values = [item.avg_daily_rides for item in summaries]
        total_values = [float(item.total_rides) for item in summaries]

        network = self._analytics.network_trends(
            dataset=dataset,
            start_date=start,
            end_date=end,
            granularity="day",
            metric="total_rides",
        )
        network_values = [point.rides for point in network.series]
        quality = self._analytics.quality_report(
            dataset=dataset,
            start_date=start,
            end_date=end,
            expected_routes_source="known_catalog",
            sample_limit=1,
        )
        contribution = self._analytics.network_contribution(
            dataset=dataset, start_date=start, end_date=end, limit=10
        )
        top_ten_share = sum(item.share_pct for item in contribution.contributions)

        patterns: list[RoutePatternResponse] = []
        by_route = {item.route: item for item in summaries}
        for route in selected:
            points = daily.get(route, [])
            values = [point.rides for point in points]
            summary = by_route.get(route)
            if summary is None:
                continue
            mean_value = summary.avg_daily_rides
            variance = (
                sum((value - mean_value) ** 2 for value in values) / len(values)
                if values
                else None
            )
            patterns.append(
                RoutePatternResponse(
                    route=route,
                    observed_days=summary.observed_days,
                    coverage_fraction=summary.coverage_fraction,
                    total_rides=summary.total_rides,
                    avg_daily_rides=summary.avg_daily_rides,
                    min_daily_rides=min(values) if values else None,
                    max_daily_rides=max(values) if values else None,
                    std_dev_daily_rides=sqrt(variance) if variance is not None else None,
                    first_date=min((point.period_start for point in points), default=None),
                    last_date=max((point.period_end for point in points), default=None),
                )
            )

        findings: list[EdaFindingResponse] = [
            EdaFindingResponse(
                code="route_count",
                severity="info",
                message="Routes with at least one observation in the selected window.",
                value=len(summaries),
            ),
            EdaFindingResponse(
                code="missing_route_day_count",
                severity=(
                    "warning" if quality.summary.missing_route_day_count > 0 else "info"
                ),
                message="Observed route-days divided by expected known-catalog route-days.",
                value=quality.summary.missing_route_day_count,
            ),
            EdaFindingResponse(
                code="top_ten_route_share_pct",
                severity="info",
                message="Share of observed network rides held by the top ten routes.",
                value=round(top_ten_share, 4),
            ),
        ]
        leader = _highest_average_route(patterns)
        if leader is not None:
            findings.append(
                EdaFindingResponse(
                    code="highest_avg_daily_route",
                    severity="info",
                    message="Highest observed average daily rides among bounded route patterns.",
                    value=leader.route,
                )
            )

        return EdaSummaryResponse(
            generated_at=datetime.now(timezone.utc),
            meta=meta,
            window=WindowResponse(start=start, end=end),
            dataset=meta.dataset,
            route_count=len(summaries),
            observation_count=sum(item.observed_days for item in summaries),
            descriptive_statistics=[
                _describe("route_avg_daily_rides", avg_values),
                _describe("route_total_rides", total_values),
                _describe("observed_daily_route_rides", daily_values),
                _describe("network_daily_rides", network_values),
            ],
            distribution=_distribution(avg_values),
            route_patterns=patterns,
            findings=findings,
            methodology=[
                "Route summaries use distinct observed route-days; no missing day is filled.",
                "Standard deviation is the population standard deviation of observed values.",
                "Distribution uses ten equal-width bins over observed route average daily rides.",
                "Route patterns are bounded by the configured analytics response point limit.",
                "Network contribution uses actual rides from the same selected window.",
            ],
            limitations=list(EDA_LIMITATIONS),
        )

    def trends(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        granularity: SeriesGranularityLiteral,
    ) -> EdaTrendsResponse:
        start, end, _, meta = self._resolve_window(
            dataset, start_date, end_date, routes
        )
        series = self._analytics.temporal_series(
            dataset=dataset,
            start_date=start,
            end_date=end,
            routes=routes,
            granularity=granularity,
            metric="total_rides",
        )
        seasonality = self._analytics.day_of_week(
            dataset=dataset,
            start_date=start,
            end_date=end,
            routes=routes,
            metric="avg_daily_rides",
        )
        return EdaTrendsResponse(
            meta=meta,
            granularity=granularity,
            series=series.series,
            day_of_week=seasonality.days,
            methodology=[
                "Trend buckets are calendar day, ISO-like week, or calendar month.",
                "Day-of-week seasonality uses Monday=0 on observed route-days only.",
                "No hourly seasonal claim is made because daily ridership is the source.",
            ],
            limitations=list(EDA_LIMITATIONS),
        )

    def anomalies(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        route_limit: int,
        limit: int,
    ) -> EdaAnomaliesResponse:
        start, end, summaries, meta = self._resolve_window(
            dataset, start_date, end_date, routes
        )
        selected = self._bounded_routes(
            list(routes) if routes else self._top_routes(summaries, route_limit), start, end
        )
        daily = self._daily_by_route(dataset, start, end, selected)
        multiplier = 1.5
        candidates: list[tuple[float, EdaAnomalyResponse]] = []
        points_examined = 0
        for route, points in daily.items():
            values = [point.rides for point in points]
            if len(values) < 4:
                continue
            points_examined += len(values)
            q1 = _percentile(values, 0.25)
            q3 = _percentile(values, 0.75)
            if q1 is None or q3 is None:
                continue
            iqr = q3 - q1
            lower = q1 - multiplier * iqr
            upper = q3 + multiplier * iqr
            for point in points:
                if point.rides < lower:
                    direction: Any = "low"
                elif point.rides > upper:
                    direction = "high"
                else:
                    continue
                distance = lower - point.rides if direction == "low" else point.rides - upper
                candidates.append(
                    (
                        distance,
                        EdaAnomalyResponse(
                            route=route,
                            date=point.period_start,
                            value=point.rides,
                            direction=direction,
                            method="tukey_iqr_on_observed_daily_route_rides",
                            lower_bound=lower,
                            upper_bound=upper,
                            reason="observed value outside the route-specific 1.5*IQR fence",
                        ),
                    )
                )
        candidates.sort(key=lambda item: (-item[0], item[1].route, item[1].date))
        return EdaAnomaliesResponse(
            meta=meta,
            method="route_specific_tukey_iqr",
            iqr_multiplier=multiplier,
            routes_examined=len(daily),
            points_examined=points_examined,
            anomalies=[item[1] for item in candidates[:limit]],
            methodology=[
                "Quartiles use linear interpolation over observed daily route rides.",
                "Bounds are Q1-1.5*IQR and Q3+1.5*IQR per route.",
                "Routes with fewer than four observations are not scored.",
                "Anomalies are candidates for review, not deleted or corrected observations.",
            ],
            limitations=list(EDA_LIMITATIONS),
        )

    def correlations(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        route_limit: int,
        min_observations: int,
    ) -> EdaCorrelationsResponse:
        if min_observations < 2:
            raise AnalyticsValidationError("min_observations must be at least 2")
        start, end, summaries, meta = self._resolve_window(
            dataset, start_date, end_date, routes
        )
        candidates = list(routes) if routes else self._top_routes(summaries, route_limit)
        selected = self._bounded_routes(candidates, start, end)[:route_limit]
        daily = self._daily_by_route(dataset, start, end, selected)
        correlations: list[EdaCorrelationResponse] = []
        for route_a, route_b in combinations(sorted(daily), 2):
            left = {point.period_start: point.rides for point in daily[route_a]}
            right = {point.period_start: point.rides for point in daily[route_b]}
            shared = sorted(set(left) & set(right))
            pairs = [(left[day], right[day]) for day in shared]
            value, status = (
                _pearson(pairs) if len(pairs) >= min_observations else (None, "insufficient_samples")
            )
            reason = None
            if status == "insufficient_samples":
                reason = f"only {len(pairs)} aligned observed days"
            elif status == "zero_variance":
                reason = "one or both routes have zero variance in the aligned window"
            correlations.append(
                EdaCorrelationResponse(
                    route_a=route_a,
                    route_b=route_b,
                    pearson_r=value,
                    aligned_days=len(pairs),
                    status=status,
                    reason=reason,
                )
            )
        correlations.sort(
            key=lambda item: (
                item.status != "computed",
                -abs(item.pearson_r or 0.0),
                item.route_a,
                item.route_b,
            )
        )
        return EdaCorrelationsResponse(
            meta=meta,
            correlations=correlations,
            routes_examined=len(daily),
            min_observations=min_observations,
            methodology=[
                "Pearson correlation uses only dates observed for both routes.",
                "Pairs below min_observations are returned with status insufficient_samples.",
                "Zero-variance pairs are returned without a coefficient.",
                "Coefficients are descriptive and are not causal or performance claims.",
            ],
            limitations=list(EDA_LIMITATIONS),
        )
