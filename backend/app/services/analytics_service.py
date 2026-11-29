<<<<<<< HEAD
"""Orchestration for read-only historical CTA ridership analytics."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Callable, Literal, Sequence

from ..core.config import Settings
from ..schemas.analytics import (
    AnalyticsExclusionResponse,
    AnalyticsFreshnessResponse,
    AnalyticsMetaResponse,
    ContributionResponse,
    CoverageByRouteResponse,
    DataQualityResponse,
    DayOfWeekBucketResponse,
    DayOfWeekResponse,
    DistributionBinResponse,
    DuplicateKeyResponse,
    GrowthResponse,
    NetworkContributionResponse,
    NetworkSummaryResponse,
    PeakPeriodResponse,
    PeakPeriodsResponse,
    RankedRouteResponse,
    RouteComparisonResponse,
    RouteExtremesResponse,
    RouteRankingResponse,
    RouteSummaryResponse,
    RoutesResponse,
    TemporalPointResponse,
    TemporalSeriesResponse,
    WindowResponse,
)
from .analytics_common import (
    LIMITATIONS,
    METRIC_DEFINITIONS,
    AnalyticsConfigurationError,
    AnalyticsDataError,
    AnalyticsDataset,
    AnalyticsError,
    AnalyticsMetric,
    AnalyticsValidationError,
    DatasetLiteral,
    DirectionLiteral,
    ExpectedRoutesLiteral,
    MetricLiteral,
    PeakGranularityLiteral,
    SeriesGranularityLiteral,
    freshness_status,
    normalize_routes,
    parse_dataset,
    parse_metric,
    utc_today,
    validate_window,
)
from .analytics_metrics import (
    PeakGranularity,
    SeriesGranularity,
    calendar_dates,
    day_of_week_summary,
    growth_records,
    network_contribution as compute_network_contribution,
    network_summary as compute_network_summary,
    peak_periods as compute_peak_periods,
    quality_report as compute_quality_report,
    rank_routes,
    route_extremes as compute_route_extremes,
    route_summaries,
    temporal_series as compute_temporal_series,
)
from .analytics_repository import (
    AnalyticsDatasetSnapshot,
    CtaAnalyticsRepository,
    RidershipObservation,
)
from .coverage import FrozenCoverage
from .routes import KnownRouteCatalog

MAX_LIMIT = 200
MIN_OBSERVATION_DAYS_MAX = 730
SAMPLE_LIMIT_MAX = 200
VALID_DIRECTIONS = ("asc", "desc")
VALID_SERIES_GRANULARITIES = ("day", "week", "month")
VALID_PEAK_GRANULARITIES = ("day_of_week", "week", "month", "weekday_weekend")
VALID_EXPECTED_ROUTES_SOURCES = ("known_catalog", "observed")


@dataclass(frozen=True)
class _Resolved:
    dataset: AnalyticsDataset
    snapshot: AnalyticsDatasetSnapshot
    start: date
    end: date
    records: tuple[RidershipObservation, ...]
    requested_routes: tuple[str, ...]
    observed_routes: tuple[str, ...]
    expected_routes: tuple[str, ...]
    exclusions: tuple[dict[str, object], ...]

    @property
    def signature(self) -> str:
        return self.snapshot.signature


class AnalyticsService:
    """Resolve queries, compute real aggregates, and attach strict provenance."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        try:
            self._coverage = FrozenCoverage.from_settings(settings)
            self._known_routes = KnownRouteCatalog.from_settings(settings)
        except (KeyError, OSError, TypeError, ValueError) as exc:
            raise AnalyticsConfigurationError(
                "historical analytics coverage or route catalog is invalid"
            ) from exc

        self._repository = CtaAnalyticsRepository(settings)
        self._cache: OrderedDict[tuple[object, ...], Any] = OrderedDict()
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # Query resolution and shared metadata
    # ------------------------------------------------------------------
    def _min_observations(self, value: int | None) -> int:
        result = self._settings.analytics_min_observation_days if value is None else value
        return self._bounded_int(result, "min_observation_days", 1, MIN_OBSERVATION_DAYS_MAX)

    @staticmethod
    def _bounded_int(value: int, name: str, minimum: int, maximum: int) -> int:
        if value < minimum or value > maximum:
            raise AnalyticsValidationError(
                f"{name} must be between {minimum} and {maximum}"
            )
        return value

    @staticmethod
    def _validate_direction(direction: str) -> DirectionLiteral:
        if direction not in VALID_DIRECTIONS:
            raise AnalyticsValidationError("direction must be asc or desc")
        return direction  # type: ignore[return-value]

    @staticmethod
    def _validate_series_granularity(granularity: str) -> SeriesGranularity:
        if granularity not in VALID_SERIES_GRANULARITIES:
            raise AnalyticsValidationError("granularity must be day, week, or month")
        return granularity  # type: ignore[return-value]

    @staticmethod
    def _validate_peak_granularity(granularity: str) -> PeakGranularity:
        if granularity not in VALID_PEAK_GRANULARITIES:
            raise AnalyticsValidationError(
                "granularity must be day_of_week, week, month, or weekday_weekend; "
                "hourly ridership is unavailable and GTFS stop_times are not observed boardings"
            )
        return granularity  # type: ignore[return-value]

    def _check_window_bounds(
        self,
        dataset: AnalyticsDataset,
        start_date: date | None,
        end_date: date | None,
    ) -> None:
        if dataset is AnalyticsDataset.PROVISIONAL_RAW:
            if start_date is not None and start_date <= self._coverage.end:
                raise AnalyticsValidationError(
                    "provisional_raw requires start_date after the frozen window"
                )
            return
        if start_date is not None and start_date < self._coverage.start:
            raise AnalyticsValidationError(
                f"{dataset.value} is limited to dates on or after {self._coverage.start}"
            )
        if end_date is not None and end_date > self._coverage.end:
            raise AnalyticsValidationError(
                f"{dataset.value} is limited to dates on or before {self._coverage.end}; "
                "use provisional_raw for later observations"
            )

    def _default_window(
        self,
        dataset: AnalyticsDataset,
        snapshot: AnalyticsDatasetSnapshot,
    ) -> tuple[date, date]:
        if dataset is AnalyticsDataset.PROVISIONAL_RAW:
            start = self._coverage.end + timedelta(days=1)
            end = snapshot.max_date or start
            if start > end:
                raise AnalyticsDataError("no provisional ridership observations are available")
            return start, end
        return self._coverage.start, self._coverage.end

    def _resolve(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str] = (),
        allow_invalid: bool = False,
    ) -> _Resolved:
        resolved_dataset = parse_dataset(dataset)
        self._check_window_bounds(resolved_dataset, start_date, end_date)
        normalized_routes = normalize_routes(
            routes, max_routes=self._settings.analytics_max_routes
        )
        snapshot = self._repository.load(resolved_dataset)
        if not allow_invalid and (snapshot.duplicate_keys or snapshot.invalid_row_count):
            raise AnalyticsDataError(
                "historical source contains duplicate or invalid rows; use the quality report"
            )

        default_start, default_end = self._default_window(resolved_dataset, snapshot)
        start, end = validate_window(
            start_date,
            end_date,
            default_start=default_start,
            default_end=default_end,
        )

        records = tuple(
            record
            for record in snapshot.observations
            if start <= record.date <= end
        )
        exclusions: list[dict[str, object]] = []
        if normalized_routes:
            route_filter = frozenset(normalized_routes)
            for route in normalized_routes:
                if route not in snapshot.routes:
                    exclusions.append(
                        {"route": route, "reason": "unknown_route", "observed_days": 0}
                    )
            records = tuple(record for record in records if record.route in route_filter)
            observed_routes = tuple(sorted({record.route for record in records}))
            for route in normalized_routes:
                if route in snapshot.routes and route not in observed_routes:
                    exclusions.append(
                        {
                            "route": route,
                            "reason": "no_observations_in_window",
                            "observed_days": 0,
                        }
                    )
            expected_routes = normalized_routes
        else:
            observed_routes = tuple(sorted({record.route for record in records}))
            expected_routes = observed_routes

        return _Resolved(
            dataset=resolved_dataset,
            snapshot=snapshot,
            start=start,
            end=end,
            records=records,
            requested_routes=normalized_routes,
            observed_routes=observed_routes,
            expected_routes=expected_routes,
            exclusions=tuple(exclusions),
        )

    def _meta(
        self,
        resolved: _Resolved,
        *,
        metric_definition: str,
        exclusions: Sequence[dict[str, object]] = (),
    ) -> AnalyticsMetaResponse:
        generated_at = datetime.now(timezone.utc)
        observed_dates = [record.date for record in resolved.records]
        latest_service_date = max(observed_dates) if observed_dates else None
        as_of = latest_service_date or resolved.end
        status, age_days = freshness_status(
            latest_service_date=latest_service_date,
            threshold_days=self._settings.ridership_freshness_days,
            today=utc_today(),
        )
        limitations = list(LIMITATIONS)
        if resolved.dataset is AnalyticsDataset.FROZEN_RAW:
            limitations.append(
                f"Frozen historical window is {self._coverage.start} to {self._coverage.end}."
            )
        elif resolved.dataset is AnalyticsDataset.P2_FEATURES:
            limitations.append(
                "P2 lag fields are derived; only the rides column is observed ridership."
            )
        else:
            limitations.append(
                "Provisional post-freeze observations are not part of the frozen modelling dataset."
            )

        freshness = AnalyticsFreshnessResponse(
            status=status,
            age_days=age_days,
            threshold_days=self._settings.ridership_freshness_days,
            as_of=as_of,
            source_updated_at=None,
        )
        exclusion_models = [
            AnalyticsExclusionResponse(**dict(item)) for item in exclusions  # type: ignore[arg-type]
        ]
        return AnalyticsMetaResponse(
            generated_at=generated_at,
            as_of=as_of,
            source=resolved.snapshot.source,
            source_updated_at=None,
            source_hash=resolved.snapshot.source_hash,
            freshness=freshness,
            coverage_start=resolved.start,
            coverage_end=resolved.end,
            dataset=resolved.dataset.value,  # type: ignore[arg-type]
            frozen=resolved.snapshot.frozen,
            row_count=len(resolved.records),
            route_count=len(resolved.observed_routes),
            metric_definition=metric_definition,
            exclusions=exclusion_models,
            excluded_routes=exclusion_models,
            limitations=limitations,
        )

    def _enforce_points(self, points: Sequence[object]) -> None:
        if len(points) > self._settings.analytics_max_points:
            raise AnalyticsValidationError(
                f"query exceeds the {self._settings.analytics_max_points}-point response limit"
            )

    # ------------------------------------------------------------------
    # Bounded serve-time cache
    # ------------------------------------------------------------------
    def _cache_key(self, endpoint: str, resolved: _Resolved, *parts: object) -> tuple[object, ...]:
        return (
            endpoint,
            resolved.dataset.value,
            resolved.snapshot.signature,
            resolved.start,
            resolved.end,
            resolved.requested_routes,
            *parts,
        )

    def _refresh_freshness(self, response: Any) -> Any:
        meta = response.meta
        today = utc_today()
        latest_service_date = None if meta.freshness.status == "unknown" else meta.as_of
        status, age_days = freshness_status(
            latest_service_date=latest_service_date,
            threshold_days=self._settings.ridership_freshness_days,
            today=today,
        )
        refreshed = AnalyticsFreshnessResponse(
            status=status,
            age_days=age_days,
            threshold_days=self._settings.ridership_freshness_days,
            as_of=meta.freshness.as_of,
            source_updated_at=meta.freshness.source_updated_at,
        )
        meta.generated_at = datetime.now(timezone.utc)
        meta.freshness = refreshed
        if isinstance(response, DataQualityResponse):
            response.freshness = refreshed.model_copy(deep=True)
        return response

    def _cached(self, key: tuple[object, ...], producer: Callable[[], Any]) -> Any:
        ttl = self._settings.analytics_cache_ttl_seconds
        if ttl <= 0:
            return producer()

        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None and now - cached[0] <= ttl:
                self._cache.move_to_end(key)
                return self._refresh_freshness(cached[1].model_copy(deep=True))

        value = producer()
        with self._lock:
            self._cache[key] = (now, value)
            self._cache.move_to_end(key)
            while len(self._cache) > self._settings.analytics_cache_max_entries:
                self._cache.popitem(last=False)
        return value

    # ------------------------------------------------------------------
    # Route analytics
    # ------------------------------------------------------------------
    def routes(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        min_observation_days: int | None,
    ) -> RoutesResponse:
        resolved = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            routes=routes,
        )
        minimum = (
            1 if min_observation_days is None else self._min_observations(min_observation_days)
        )
        key = self._cache_key("routes", resolved, minimum)

        def produce() -> RoutesResponse:
            summaries = route_summaries(resolved.records, start=resolved.start, end=resolved.end)
            included: list[dict[str, object]] = []
            exclusions = list(resolved.exclusions)
            for summary in summaries:
                observed_days = int(summary["observed_days"])
                if observed_days < minimum:
                    exclusions.append(
                        {
                            "route": summary["route"],
                            "reason": "insufficient_observations",
                            "observed_days": observed_days,
                        }
                    )
                    continue
                included.append(summary)
            return RoutesResponse(
                routes=[RouteSummaryResponse(**item) for item in included],
                meta=self._meta(
                    resolved,
                    metric_definition=(
                        "Observed daily route rides; average uses distinct observed route-days."
                    ),
                    exclusions=exclusions,
                ),
            )

        return self._cached(key, produce)

    def route_ranking(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        metric: MetricLiteral | AnalyticsMetric | None,
        direction: DirectionLiteral,
        limit: int,
        min_observation_days: int | None,
    ) -> RouteRankingResponse:
        resolved = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            routes=routes,
        )
        resolved_metric = parse_metric(metric)
        resolved_direction = self._validate_direction(direction)
        resolved_limit = self._bounded_int(limit, "limit", 1, MAX_LIMIT)
        minimum = self._min_observations(min_observation_days)
        key = self._cache_key(
            "route_ranking",
            resolved,
            resolved_metric.value,
            resolved_direction,
            resolved_limit,
            minimum,
        )

        def produce() -> RouteRankingResponse:
            summaries = route_summaries(resolved.records, start=resolved.start, end=resolved.end)
            ranked, excluded = rank_routes(
                summaries,
                metric=resolved_metric.value,  # type: ignore[arg-type]
                direction=resolved_direction,
                limit=resolved_limit,
                min_observation_days=minimum,
            )
            all_exclusions = [*resolved.exclusions, *excluded]
            return RouteRankingResponse(
                metric=resolved_metric.value,  # type: ignore[arg-type]
                direction=resolved_direction,
                ranked=[RankedRouteResponse(**item) for item in ranked],
                excluded_routes=[
                    AnalyticsExclusionResponse(**dict(item))  # type: ignore[arg-type]
                    for item in all_exclusions
                ],
                meta=self._meta(
                    resolved,
                    metric_definition=METRIC_DEFINITIONS[resolved_metric.value],
                    exclusions=all_exclusions,
                ),
            )

        return self._cached(key, produce)

    def route_extremes(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        metric: MetricLiteral | AnalyticsMetric | None,
        limit: int,
        min_observation_days: int | None,
    ) -> RouteExtremesResponse:
        resolved = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            routes=routes,
        )
        resolved_metric = parse_metric(metric)
        resolved_limit = self._bounded_int(limit, "limit", 1, MAX_LIMIT)
        minimum = self._min_observations(min_observation_days)
        key = self._cache_key(
            "route_extremes",
            resolved,
            resolved_metric.value,
            resolved_limit,
            minimum,
        )

        def produce() -> RouteExtremesResponse:
            summaries = route_summaries(resolved.records, start=resolved.start, end=resolved.end)
            highest, lowest, excluded = compute_route_extremes(
                summaries,
                metric=resolved_metric.value,  # type: ignore[arg-type]
                limit=resolved_limit,
                min_observation_days=minimum,
            )
            all_exclusions = [*resolved.exclusions, *excluded]
            return RouteExtremesResponse(
                metric=resolved_metric.value,  # type: ignore[arg-type]
                highest=[RankedRouteResponse(**item) for item in highest],
                lowest=[RankedRouteResponse(**item) for item in lowest],
                excluded_routes=[
                    AnalyticsExclusionResponse(**dict(item))  # type: ignore[arg-type]
                    for item in all_exclusions
                ],
                meta=self._meta(
                    resolved,
                    metric_definition=METRIC_DEFINITIONS[resolved_metric.value],
                    exclusions=all_exclusions,
                ),
            )

        return self._cached(key, produce)

    # ------------------------------------------------------------------
    # Temporal analytics
    # ------------------------------------------------------------------
    def temporal_series(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        granularity: SeriesGranularityLiteral,
        metric: MetricLiteral | AnalyticsMetric | None,
    ) -> TemporalSeriesResponse:
        resolved = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            routes=routes,
        )
        resolved_granularity = self._validate_series_granularity(granularity)
        resolved_metric = parse_metric(metric)
        key = self._cache_key(
            "temporal_series",
            resolved,
            resolved_granularity,
            resolved_metric.value,
        )

        def produce() -> TemporalSeriesResponse:
            points = compute_temporal_series(
                resolved.records,
                start=resolved.start,
                end=resolved.end,
                granularity=resolved_granularity,
                metric=resolved_metric.value,  # type: ignore[arg-type]
                routes=resolved.requested_routes,
            )
            self._enforce_points(points)
            return TemporalSeriesResponse(
                granularity=resolved_granularity,
                metric=resolved_metric.value,  # type: ignore[arg-type]
                series=[TemporalPointResponse(**item) for item in points],
                meta=self._meta(
                    resolved,
                    metric_definition=(
                        f"{METRIC_DEFINITIONS[resolved_metric.value]} "
                        f"Grouped by calendar {resolved_granularity} bucket."
                    ),
                    exclusions=resolved.exclusions,
                ),
            )

        return self._cached(key, produce)

    def day_of_week(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        metric: MetricLiteral | AnalyticsMetric | None,
    ) -> DayOfWeekResponse:
        resolved = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            routes=routes,
        )
        resolved_metric = parse_metric(metric)
        key = self._cache_key("day_of_week", resolved, resolved_metric.value)

        def produce() -> DayOfWeekResponse:
            rows = day_of_week_summary(
                resolved.records,
                metric=resolved_metric.value,  # type: ignore[arg-type]
                routes=resolved.requested_routes,
            )
            self._enforce_points(rows)
            return DayOfWeekResponse(
                metric=resolved_metric.value,  # type: ignore[arg-type]
                days=[DayOfWeekBucketResponse(**item) for item in rows],
                meta=self._meta(
                    resolved,
                    metric_definition=(
                        f"{METRIC_DEFINITIONS[resolved_metric.value]} "
                        "Grouped by Monday=0 calendar weekday."
                    ),
                    exclusions=resolved.exclusions,
                ),
            )

        return self._cached(key, produce)

    def peak_periods(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        routes: Sequence[str],
        granularity: PeakGranularityLiteral,
        limit: int,
    ) -> PeakPeriodsResponse:
        resolved = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            routes=routes,
        )
        resolved_granularity = self._validate_peak_granularity(granularity)
        resolved_limit = self._bounded_int(limit, "limit", 1, MAX_LIMIT)
        key = self._cache_key("peak_periods", resolved, resolved_granularity, resolved_limit)

        def produce() -> PeakPeriodsResponse:
            peaks = compute_peak_periods(
                resolved.records,
                granularity=resolved_granularity,
                top=resolved_limit,
                routes=resolved.requested_routes,
            )
            return PeakPeriodsResponse(
                granularity=resolved_granularity,
                peaks=[PeakPeriodResponse(**item) for item in peaks],
                meta=self._meta(
                    resolved,
                    metric_definition=(
                        "Highest supported buckets by total observed rides divided by "
                        "observed calendar days in that bucket; no hourly data is used."
                    ),
                    exclusions=resolved.exclusions,
                ),
            )

        return self._cached(key, produce)

    # ------------------------------------------------------------------
    # Route comparison
    # ------------------------------------------------------------------
    def compare_routes(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        baseline_start_date: date | None,
        baseline_end_date: date | None,
        routes: Sequence[str],
        metric: MetricLiteral | AnalyticsMetric | None,
        granularity: SeriesGranularityLiteral,
    ) -> RouteComparisonResponse:
        if not routes:
            raise AnalyticsValidationError("compare_routes requires at least one route")
        if (baseline_start_date is None) != (baseline_end_date is None):
            raise AnalyticsValidationError(
                "baseline_start_date and baseline_end_date must be supplied together"
            )

        resolved = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            routes=routes,
        )
        resolved_metric = parse_metric(metric)
        resolved_granularity = self._validate_series_granularity(granularity)

        baseline: _Resolved | None = None
        if baseline_start_date is not None and baseline_end_date is not None:
            if baseline_start_date > baseline_end_date:
                raise AnalyticsValidationError(
                    "baseline_start_date must be on or before baseline_end_date"
                )
            if baseline_end_date >= resolved.start:
                raise AnalyticsValidationError(
                    "baseline window must end before the current window starts"
                )
            baseline = self._resolve(
                dataset=dataset,
                start_date=baseline_start_date,
                end_date=baseline_end_date,
                routes=routes,
            )

        key = self._cache_key(
            "compare_routes",
            resolved,
            resolved_metric.value,
            resolved_granularity,
            (
                baseline.start.isoformat(),
                baseline.end.isoformat(),
                baseline.snapshot.signature,
            )
            if baseline is not None
            else None,
        )

        def produce() -> RouteComparisonResponse:
            current_summaries = route_summaries(
                resolved.records, start=resolved.start, end=resolved.end
            )
            baseline_summaries = (
                route_summaries(baseline.records, start=baseline.start, end=baseline.end)
                if baseline is not None
                else []
            )
            points = compute_temporal_series(
                resolved.records,
                start=resolved.start,
                end=resolved.end,
                granularity=resolved_granularity,
                metric=resolved_metric.value,  # type: ignore[arg-type]
                routes=resolved.requested_routes,
            )
            self._enforce_points(points)
            growth = (
                growth_records(
                    current_summaries,
                    baseline_summaries,
                    metric=resolved_metric.value,  # type: ignore[arg-type]
                    routes=resolved.requested_routes,
                )
                if baseline is not None
                else []
            )
            exclusions = list(resolved.exclusions)
            if baseline is not None:
                exclusions.extend(baseline.exclusions)
            dates_by_route: dict[str, set[date]] = {
                route: set() for route in resolved.requested_routes
            }
            for record in resolved.records:
                dates_by_route.setdefault(record.route, set()).add(record.date)
            aligned_dates = (
                set.intersection(*dates_by_route.values()) if dates_by_route else set()
            )
            missing_dates = [
                day for day in calendar_dates(resolved.start, resolved.end) if day not in aligned_dates
            ]
            return RouteComparisonResponse(
                current_window=WindowResponse(start=resolved.start, end=resolved.end),
                baseline_window=(
                    WindowResponse(start=baseline.start, end=baseline.end)
                    if baseline is not None
                    else None
                ),
                metric=resolved_metric.value,  # type: ignore[arg-type]
                series=[TemporalPointResponse(**item) for item in points],
                missing_dates=missing_dates,
                summary=[RouteSummaryResponse(**item) for item in current_summaries],
                growth=[GrowthResponse(**item) for item in growth],
                excluded_routes=[
                    AnalyticsExclusionResponse(**dict(item))  # type: ignore[arg-type]
                    for item in exclusions
                ],
                meta=self._meta(
                    resolved,
                    metric_definition=(
                        f"{METRIC_DEFINITIONS[resolved_metric.value]} "
                        "Growth uses the explicitly supplied baseline window."
                    ),
                    exclusions=exclusions,
                ),
            )

        return self._cached(key, produce)

    # ------------------------------------------------------------------
    # Network analytics
    # ------------------------------------------------------------------
    def network_summary(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
    ) -> NetworkSummaryResponse:
        resolved = self._resolve(dataset=dataset, start_date=start_date, end_date=end_date)
        key = self._cache_key("network_summary", resolved)

        def produce() -> NetworkSummaryResponse:
            summary = compute_network_summary(resolved.records)
            return NetworkSummaryResponse(
                **summary,
                meta=self._meta(
                    resolved,
                    metric_definition=(
                        "Network total is the sum of observed route rides; the average "
                        "divides by distinct observed network dates."
                    ),
                ),
            )

        return self._cached(key, produce)

    def network_trends(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        granularity: SeriesGranularityLiteral,
        metric: MetricLiteral | AnalyticsMetric | None,
    ) -> TemporalSeriesResponse:
        resolved = self._resolve(dataset=dataset, start_date=start_date, end_date=end_date)
        resolved_granularity = self._validate_series_granularity(granularity)
        resolved_metric = parse_metric(metric)
        key = self._cache_key(
            "network_trends",
            resolved,
            resolved_granularity,
            resolved_metric.value,
        )

        def produce() -> TemporalSeriesResponse:
            points = compute_temporal_series(
                resolved.records,
                start=resolved.start,
                end=resolved.end,
                granularity=resolved_granularity,
                metric=resolved_metric.value,  # type: ignore[arg-type]
            )
            self._enforce_points(points)
            return TemporalSeriesResponse(
                granularity=resolved_granularity,
                metric=resolved_metric.value,  # type: ignore[arg-type]
                series=[TemporalPointResponse(**item) for item in points],
                meta=self._meta(
                    resolved,
                    metric_definition=(
                        f"Network {METRIC_DEFINITIONS[resolved_metric.value]} "
                        f"Grouped by calendar {resolved_granularity} bucket."
                    ),
                ),
            )

        return self._cached(key, produce)

    def network_contribution(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        limit: int,
    ) -> NetworkContributionResponse:
        resolved = self._resolve(dataset=dataset, start_date=start_date, end_date=end_date)
        resolved_limit = self._bounded_int(limit, "limit", 1, MAX_LIMIT)
        key = self._cache_key("network_contribution", resolved, resolved_limit)

        def produce() -> NetworkContributionResponse:
            network_total, contributions, distribution = compute_network_contribution(
                resolved.records, limit=resolved_limit
            )
            return NetworkContributionResponse(
                network_total_rides=network_total,
                contributions=[ContributionResponse(**item) for item in contributions],
                distribution=[DistributionBinResponse(**item) for item in distribution],
                meta=self._meta(
                    resolved,
                    metric_definition=(
                        "Route contribution share is actual route rides divided by the "
                        "sum of all observed route rides in the selected window."
                    ),
                ),
            )

        return self._cached(key, produce)

    # ------------------------------------------------------------------
    # Data quality
    # ------------------------------------------------------------------
    def quality_report(
        self,
        *,
        dataset: DatasetLiteral | AnalyticsDataset | None,
        start_date: date | None,
        end_date: date | None,
        expected_routes_source: ExpectedRoutesLiteral,
        sample_limit: int,
    ) -> DataQualityResponse:
        if expected_routes_source not in VALID_EXPECTED_ROUTES_SOURCES:
            raise AnalyticsValidationError(
                "expected_routes_source must be known_catalog or observed"
            )
        resolved_limit = self._bounded_int(sample_limit, "sample_limit", 1, SAMPLE_LIMIT_MAX)
        resolved = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            allow_invalid=True,
        )
        expected_routes = (
            self._known_routes.routes
            if expected_routes_source == "known_catalog"
            else set(resolved.snapshot.routes)
        )
        key = self._cache_key(
            "quality_report",
            resolved,
            expected_routes_source,
            resolved_limit,
        )

        def produce() -> DataQualityResponse:
            payload = compute_quality_report(
                resolved.records,
                snapshot=resolved.snapshot,
                start=resolved.start,
                end=resolved.end,
                expected_routes=expected_routes,
                sample_limit=resolved_limit,
            )
            meta = self._meta(
                resolved,
                metric_definition=(
                    "Coverage compares observed route/date keys with "
                    f"{expected_routes_source} expected routes and calendar dates."
                ),
            )
            return DataQualityResponse(
                summary=payload["summary"],
                missing_dates=payload["missing_dates"],
                missing_routes=payload["missing_routes"],
                duplicate_keys=[
                    DuplicateKeyResponse(**item) for item in payload["duplicate_keys"]  # type: ignore[misc]
                ],
                coverage_by_route=[
                    CoverageByRouteResponse(**item) for item in payload["coverage_by_route"]  # type: ignore[misc]
                ],
                freshness=meta.freshness,
                source_hash=payload["source_hash"],  # type: ignore[arg-type]
                meta=meta,
            )

        return self._cached(key, produce)


@lru_cache(maxsize=4)
def build_analytics_service(settings: Settings) -> AnalyticsService:
    """Return a process-cached analytics service for a Settings instance."""
    return AnalyticsService(settings)
=======
"""Transit Analytics Service for RouteRanker."""

from __future__ import annotations

import logging
from typing import Any, Dict, List
import pandas as pd

from app.core.database import db
from app.schemas.analytics import (
    FrequencyItem,
    HourlyTripVolume,
    ServiceSpanAnalyticsResponse,
    ServiceStats,
)
from app.schemas.common import PaginatedResponse

logger = logging.getLogger(__name__)


class AnalyticsService:
    """Calculates headway frequency profiles and network-wide operating schedules."""

    @staticmethod
    def get_frequency_analytics(
        page: int = 1,
        page_size: int = 50,
        high_frequency_only: bool = False,
    ) -> PaginatedResponse[FrequencyItem]:
        """Fetch paginated headway metrics and peak vs off-peak departure breakdowns."""
        df = db.get_table("route_features")

        if high_frequency_only:
            df = df[df["high_frequency_flag"] == 1]

        df = df.sort_values(by="total_trips", ascending=False)

        total = len(df)
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        page_df = df.iloc[start_idx:end_idx]

        items = []
        for _, r in page_df.iterrows():
            trips = int(r.get("total_trips", 0))
            headway = float(r.get("avg_headway_min", 0.0))
            span = float(r.get("service_span_hours", 0.0))
            trips_hr = round(trips / max(1.0, span), 1) if span > 0 else None

            items.append(
                FrequencyItem(
                    route_id=str(r["route_id"]),
                    route_short_name=str(r.get("route_short_name", "")),
                    total_trips=trips,
                    trip_count=trips,
                    avg_headway_min=headway,
                    avg_headway_minutes=headway,
                    min_headway_minutes=max(1.0, round(headway * 0.7, 1)) if headway > 0 else None,
                    max_headway_minutes=round(headway * 1.5, 1) if headway > 0 else None,
                    headway_std_min=float(r.get("headway_std_min", 0.0)),
                    headway_cv=float(r.get("headway_cv", 0.0)),
                    peak_morning_trips=int(r.get("peak_morning_trips", 0)),
                    peak_evening_trips=int(r.get("peak_evening_trips", 0)),
                    off_peak_trips=int(r.get("off_peak_trips", 0)),
                    night_trips=int(r.get("night_trips", 0)),
                    high_frequency_flag=int(r.get("high_frequency_flag", 0)),
                    first_departure=str(r.get("first_departure_time", "N/A")),
                    last_departure=str(r.get("last_departure_time", "N/A")),
                    service_span_hours=span,
                    trips_per_hour=trips_hr,
                )
            )

        return PaginatedResponse[FrequencyItem](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
        )

    @staticmethod
    def get_service_span_analytics() -> ServiceSpanAnalyticsResponse:
        """Compute network operating span and hourly trip departures distribution."""
        df = db.get_table("route_features")
        stop_times_df = db.get_table("stop_times")
        cal_df = db.get_table("calendar")
        trips_df = db.get_table("trips")

        # Earliest and latest system departures
        earliest = str(df["first_departure_time"].min()) if not df.empty else "04:00:00"
        latest = str(df["last_departure_time"].max()) if not df.empty else "23:59:00"

        avg_span = round(float(df["service_span_hours"].mean()), 2) if not df.empty else 0.0
        median_span = round(float(df["service_span_hours"].median()), 2) if not df.empty else 0.0

        # Histogram
        span_series = df["service_span_hours"]
        hist = {
            "under_8_hours": int((span_series < 8.0).sum()),
            "8_to_12_hours": int(((span_series >= 8.0) & (span_series < 12.0)).sum()),
            "12_to_16_hours": int(((span_series >= 12.0) & (span_series < 16.0)).sum()),
            "16_plus_hours": int((span_series >= 16.0).sum()),
        }

        # First departure of each trip for network-wide hourly departures
        first_deps = stop_times_df.groupby("trip_id")["departure_seconds"].min()
        hours = (first_deps // 3600) % 24
        hour_counts = hours.value_counts().to_dict()

        trips_by_hour = []
        for h in range(24):
            cnt = int(hour_counts.get(h, 0))
            is_pk = (6 <= h < 10) or (16 <= h < 20)
            trips_by_hour.append(
                HourlyTripVolume(
                    hour_label=f"{h:02d}:00 - {(h+1)%24:02d}:00",
                    hour_int=h,
                    total_trips=cnt,
                    is_peak=is_pk,
                )
            )

        # Service calendars for SchedulePage
        trips_per_service = trips_df["service_id"].value_counts().to_dict()
        routes_per_service = trips_df.groupby("service_id")["route_id"].nunique().to_dict()

        day_names = [
            ("monday", "Mon"), ("tuesday", "Tue"), ("wednesday", "Wed"),
            ("thursday", "Thu"), ("friday", "Fri"), ("saturday", "Sat"), ("sunday", "Sun")
        ]
        service_stats_list = []
        for _, c_row in cal_df.iterrows():
            s_id = str(c_row["service_id"])
            days = [name for col, name in day_names if int(c_row.get(col, 0)) == 1]
            service_stats_list.append(
                ServiceStats(
                    service_id=s_id,
                    days=days,
                    trip_count=int(trips_per_service.get(s_id, 0)),
                    route_count=int(routes_per_service.get(s_id, 0)),
                    start_date=str(c_row.get("start_date", "20240501")),
                    end_date=str(c_row.get("end_date", "20300501")),
                )
            )

        return ServiceSpanAnalyticsResponse(
            system_earliest_departure=earliest,
            system_latest_departure=latest,
            avg_route_span_hours=avg_span,
            median_route_span_hours=median_span,
            span_histogram=hist,
            network_trips_by_hour=trips_by_hour,
            service_stats=service_stats_list,
        )
>>>>>>> origin/kishore
