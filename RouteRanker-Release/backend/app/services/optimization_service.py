<<<<<<< HEAD
"""Route optimization orchestration over verified historical evidence.

This service composes Phase 3 analytics, the existing ridership repository, and
the verified GTFS-derived schedule repository. It does not train or invoke the
forecasting model, read live telemetry, impute missing observations, or present
hypothetical scenarios as real CTA operations.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from threading import RLock
from typing import Any, Callable, Mapping

from ..core.config import Settings
from ..schemas.analytics import AnalyticsMetaResponse, RouteSummaryResponse, RoutesResponse, WindowResponse
from ..schemas.optimization import (
    DemandServiceComparisonResponse,
    OptimizationDemandBandEntryResponse,
    OptimizationDemandBandsResponse,
    OptimizationOpportunitiesResponse,
    OptimizationOpportunityResponse,
    OptimizationSummaryResponse,
    ScenarioChangeResponse,
    ScenarioMetricsResponse,
    ScenarioRequest,
    ScenarioResponse,
    ScheduledServiceMetricsResponse,
    ScheduleProvenanceResponse,
)
from .analytics_common import (
    AnalyticsConfigurationError,
    AnalyticsDataset,
    AnalyticsMetric,
    AnalyticsValidationError,
    MetricLiteral,
    parse_dataset,
    parse_metric,
)
from .analytics_metrics import calendar_dates
from .analytics_repository import CtaAnalyticsRepository
from .analytics_service import AnalyticsService, MAX_LIMIT
from .history import normalize_route
from .optimization_schedule_repository import (
    SCHEDULE_LIMITATIONS,
    ScheduledServiceRecord,
    ScheduledServiceRepository,
    ScheduledServiceSnapshot,
)
from .routes import KnownRouteCatalog

OPTIMIZATION_ASSUMPTIONS: tuple[str, ...] = (
    "Ridership values are real observed daily rides from the selected Phase 3 dataset.",
    "Schedule values are real GTFS-derived route-day trips and service hours from the hash-verified CSV.",
    "No missing ridership or schedule value is imputed, interpolated, or zero-filled.",
    "Scenario trip deltas apply uniformly to each observed schedule row; multipliers scale trips and hours together.",
    "User constraints, when supplied, bound the proposed mean scheduled trips over the evaluated rows.",
)

OPTIMIZATION_LIMITATIONS: tuple[str, ...] = (
    "Optimization scenarios are hypothetical service changes, not real CTA operations.",
    "Scenario changes scale verified scheduled trips and service hours only; they do not predict passenger response.",
    "Demand scores are within-window percentiles of real ridership, not absolute service-quality grades.",
    "Service-gap signals are descriptive and require aligned real ridership and schedule rows; they imply no cause.",
    "No verified passenger-capacity, operational-cost, headway, or travel-time source is consumed.",
    "The forecasting model is not invoked; route support only identifies the frozen training catalog.",
)

UNAVAILABLE_ESTIMATES: tuple[str, ...] = (
    "capacity_change: null because no verified passenger-capacity source exists.",
    "headway_change: unavailable because GTFS frequencies.txt contains no data rows.",
    "ridership_response: not modelled; scenarios do not predict passenger demand changes.",
    "operational_cost: unavailable because no verified cost source exists.",
    "travel_time_change: unavailable because no verified travel-time source or model is used.",
)

DemandScoreMap = Mapping[str, float]
AlignedByRoute = Mapping[str, "_AlignedMetrics"]


@dataclass(frozen=True)
class _AlignedMetrics:
    """Descriptive metrics computed only on aligned real route-dates."""

    route: str
    aligned_days: int
    avg_daily_rides: float
    avg_scheduled_trips: float
    rides_per_scheduled_trip: float


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _percentile_rank(values: tuple[float, ...], target: float) -> float:
    """Return a deterministic midrank percentile in the closed range 0-100."""
    if not values:
        return 0.0
    if len(values) == 1:
        return 50.0
    less = sum(1 for value in values if value < target - 1e-12)
    equal = sum(
        1 for value in values if math.isclose(value, target, rel_tol=1e-12, abs_tol=1e-12)
    )
    score = 100.0 * (less + max(0, equal - 1) / 2.0) / (len(values) - 1)
    return max(0.0, min(100.0, score))


def _quantile(values: tuple[float, ...], fraction: float) -> float | None:
    """Return a linearly interpolated quantile; no value is invented."""
    if not values:
        return None
    ordered = tuple(sorted(values))
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * (len(ordered) - 1)
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _demand_band(score: float | None) -> str:
    if score is None:
        return "unavailable"
    if score >= 75.0:
        return "high_demand"
    if score <= 25.0:
        return "low_demand"
    return "typical"


class OptimizationService:
    """Build evidence-backed route summaries and hypothetical scenarios."""

    def __init__(self, settings: Settings, analytics: AnalyticsService) -> None:
        self._settings = settings
        self._analytics = analytics
        self._history = CtaAnalyticsRepository(settings)
        self._schedules = ScheduledServiceRepository(settings)
        try:
            self._known_routes = KnownRouteCatalog.from_settings(settings)
        except (KeyError, OSError, TypeError, ValueError) as exc:
            raise AnalyticsConfigurationError(
                "optimization route catalog is invalid"
            ) from exc
        self._cache: OrderedDict[tuple[object, ...], Any] = OrderedDict()
        self._lock = RLock()

    # ------------------------------------------------------------------
    # Shared resolution and provenance
    # ------------------------------------------------------------------
    def _cached(self, key: tuple[object, ...], producer: Callable[[], Any]) -> Any:
        ttl = self._settings.analytics_cache_ttl_seconds
        if ttl <= 0:
            return producer()
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None and now - cached[0] <= ttl:
                self._cache.move_to_end(key)
                return cached[1]
        value = producer()
        with self._lock:
            self._cache[key] = (now, value)
            self._cache.move_to_end(key)
            while len(self._cache) > max(1, self._settings.analytics_cache_max_entries):
                self._cache.popitem(last=False)
        return value

    def _resolve(
        self,
        *,
        dataset: Any,
        start_date: date | None,
        end_date: date | None,
        metric: Any,
    ) -> tuple[AnalyticsDataset, AnalyticsMetric, date, date, AnalyticsMetaResponse]:
        resolved_dataset = parse_dataset(dataset)
        resolved_metric = parse_metric(metric)
        # Phase 3 owns dataset bounds, default windows, and fail-closed source checks.
        probe = self._analytics.network_summary(
            dataset=resolved_dataset, start_date=start_date, end_date=end_date
        )
        return (
            resolved_dataset,
            resolved_metric,
            probe.meta.coverage_start,
            probe.meta.coverage_end,
            probe.meta,
        )

    def _normalize_route(self, raw: str) -> str:
        try:
            return normalize_route(raw)
        except ValueError as exc:
            raise AnalyticsValidationError(str(exc)) from exc

    def _validate_route(self, raw: str, dataset: AnalyticsDataset) -> str:
        route = self._normalize_route(raw)
        history_snapshot = self._history.load(dataset)
        schedule_snapshot = self._schedules.load()
        if route not in history_snapshot.routes and route not in schedule_snapshot.routes:
            raise AnalyticsValidationError(f"unknown CTA route: {route}")
        return route

    @staticmethod
    def _window(start: date, end: date) -> WindowResponse:
        return WindowResponse(start=start, end=end)

    @staticmethod
    def _limitations(meta: AnalyticsMetaResponse) -> list[str]:
        return _unique(
            [*meta.limitations, *SCHEDULE_LIMITATIONS, *OPTIMIZATION_LIMITATIONS]
        )

    @staticmethod
    def _provenance(snapshot: ScheduledServiceSnapshot) -> ScheduleProvenanceResponse:
        return ScheduleProvenanceResponse(
            source=snapshot.source,
            source_hash=snapshot.source_hash,
            manifest_hash=snapshot.manifest_hash,
            manifest_verified=snapshot.manifest_verified,
            loaded_at=snapshot.loaded_at,
            coverage_start=snapshot.min_date,
            coverage_end=snapshot.max_date,
            row_count=snapshot.row_count,
            source_snapshots=list(snapshot.source_snapshots),
            limitations=list(SCHEDULE_LIMITATIONS),
        )

    # ------------------------------------------------------------------
    # Demand evidence
    # ------------------------------------------------------------------
    def _demand_routes(
        self, dataset: AnalyticsDataset, start: date, end: date
    ) -> RoutesResponse:
        return self._analytics.routes(
            dataset=dataset,
            start_date=start,
            end_date=end,
            routes=(),
            min_observation_days=1,
        )

    @staticmethod
    def _metric_value(summary: RouteSummaryResponse, metric: AnalyticsMetric) -> float:
        return float(
            summary.total_rides
            if metric is AnalyticsMetric.TOTAL_RIDES
            else summary.avg_daily_rides
        )

    def _scores(
        self, summaries: tuple[RouteSummaryResponse, ...], metric: AnalyticsMetric
    ) -> DemandScoreMap:
        values = tuple(self._metric_value(item, metric) for item in summaries)
        return {
            item.route: _percentile_rank(values, self._metric_value(item, metric))
            for item in summaries
        }

    def demand_bands(
        self,
        *,
        dataset: Any,
        start_date: date | None,
        end_date: date | None,
        metric: MetricLiteral | AnalyticsMetric | None,
    ) -> OptimizationDemandBandsResponse:
        resolved_dataset, resolved_metric, start, end, meta = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            metric=metric,
        )
        response = self._demand_routes(resolved_dataset, start, end)
        scores = self._scores(tuple(response.routes), resolved_metric)
        high: list[OptimizationDemandBandEntryResponse] = []
        low: list[OptimizationDemandBandEntryResponse] = []
        typical: list[OptimizationDemandBandEntryResponse] = []
        for summary in sorted(response.routes, key=lambda item: (-scores[item.route], item.route)):
            score = scores[summary.route]
            entry = OptimizationDemandBandEntryResponse(
                route=summary.route,
                observed_days=summary.observed_days,
                total_rides=summary.total_rides,
                avg_daily_rides=summary.avg_daily_rides,
                demand_score=score,
                demand_band=_demand_band(score),  # type: ignore[arg-type]
            )
            if score >= 75.0:
                high.append(entry)
            elif score <= 25.0:
                low.append(entry)
            else:
                typical.append(entry)
        return OptimizationDemandBandsResponse(
            window=self._window(start, end),
            dataset=resolved_dataset.value,  # type: ignore[arg-type]
            metric=resolved_metric.value,  # type: ignore[arg-type]
            high_demand=high,
            low_demand=low,
            typical=typical,
            assumptions=list(OPTIMIZATION_ASSUMPTIONS),
            limitations=self._limitations(meta),
            meta=meta,
        )

    # ------------------------------------------------------------------
    # Schedule and aligned evidence
    # ------------------------------------------------------------------
    @staticmethod
    def _schedule_records(
        snapshot: ScheduledServiceSnapshot, route: str, start: date, end: date
    ) -> tuple[ScheduledServiceRecord, ...]:
        return tuple(
            sorted(
                (
                    record
                    for record in snapshot.records.values()
                    if record.route == route and start <= record.service_date <= end
                ),
                key=lambda item: item.service_date,
            )
        )

    @staticmethod
    def _schedule_metrics(
        records: tuple[ScheduledServiceRecord, ...],
        start: date,
        end: date,
        route: str,
        snapshot: ScheduledServiceSnapshot,
    ) -> ScheduledServiceMetricsResponse:
        if not records:
            reason = (
                "route_not_in_schedule_source"
                if route not in snapshot.routes
                else "no_schedule_rows_in_window"
            )
            return ScheduledServiceMetricsResponse(
                availability="unavailable",
                observation_days=0,
                expected_days=len(calendar_dates(start, end)),
                reason=reason,
                source_snapshots=[],
            )
        return ScheduledServiceMetricsResponse(
            availability="available",
            observation_days=len(records),
            expected_days=len(calendar_dates(start, end)),
            avg_scheduled_trips=sum(item.scheduled_trips for item in records) / len(records),
            avg_scheduled_service_hours=sum(item.scheduled_service_hours for item in records)
            / len(records),
            source_snapshots=sorted(
                {item.source_snapshot for item in records if item.source_snapshot}
            ),
            reason=None,
        )

    def _aligned_metrics(
        self,
        dataset: AnalyticsDataset,
        start: date,
        end: date,
        summaries: tuple[RouteSummaryResponse, ...],
        schedule_snapshot: ScheduledServiceSnapshot,
    ) -> AlignedByRoute:
        key = (
            "aligned",
            dataset.value,
            start,
            end,
            schedule_snapshot.source_hash,
            tuple(sorted(item.route for item in summaries)),
        )

        def produce() -> Mapping[str, _AlignedMetrics]:
            history_snapshot = self._history.load(dataset)
            observed_routes = {item.route for item in summaries}
            rides_by_route: dict[str, dict[date, int]] = {}
            for route in observed_routes:
                rides_by_route[route] = {
                    item.date: item.rides
                    for item in history_snapshot.by_route.get(route, ())
                    if start <= item.date <= end
                }
            schedule_by_route: dict[str, dict[date, ScheduledServiceRecord]] = {}
            for record in schedule_snapshot.records.values():
                if record.route in observed_routes and start <= record.service_date <= end:
                    schedule_by_route.setdefault(record.route, {})[
                        record.service_date
                    ] = record
            aligned: dict[str, _AlignedMetrics] = {}
            for route in sorted(observed_routes):
                dates = sorted(
                    set(rides_by_route.get(route, {})) & set(schedule_by_route.get(route, {}))
                )
                if not dates:
                    continue
                total_rides = sum(rides_by_route[route][day] for day in dates)
                total_trips = sum(
                    schedule_by_route[route][day].scheduled_trips for day in dates
                )
                if total_trips <= 0:
                    continue
                aligned[route] = _AlignedMetrics(
                    route=route,
                    aligned_days=len(dates),
                    avg_daily_rides=total_rides / len(dates),
                    avg_scheduled_trips=total_trips / len(dates),
                    rides_per_scheduled_trip=total_rides / total_trips,
                )
            return aligned

        return self._cached(key, produce)

    @staticmethod
    def _comparison(
        aligned: _AlignedMetrics | None,
    ) -> DemandServiceComparisonResponse:
        if aligned is None:
            return DemandServiceComparisonResponse(
                availability="unavailable",
                aligned_days=0,
                reason="no_aligned_ridership_and_schedule_dates",
            )
        return DemandServiceComparisonResponse(
            availability="available",
            aligned_days=aligned.aligned_days,
            avg_daily_rides=aligned.avg_daily_rides,
            avg_scheduled_trips=aligned.avg_scheduled_trips,
            rides_per_scheduled_trip=aligned.rides_per_scheduled_trip,
            reason=None,
        )

    def _gap_signals(
        self,
        summaries: tuple[RouteSummaryResponse, ...],
        scores: DemandScoreMap,
        schedule_snapshot: ScheduledServiceSnapshot,
        start: date,
        end: date,
        aligned: AlignedByRoute,
    ) -> tuple[Mapping[str, str], Mapping[str, float], float | None]:
        trip_means_by_route: dict[str, float] = {}
        for route in {item.route for item in summaries}:
            records = self._schedule_records(schedule_snapshot, route, start, end)
            if records:
                trip_means_by_route[route] = sum(
                    item.scheduled_trips for item in records
                ) / len(records)
        median_trips = _quantile(tuple(trip_means_by_route.values()), 0.5)
        ratios = tuple(item.rides_per_scheduled_trip for item in aligned.values())
        signals: dict[str, str] = {}
        utilization_percentiles: dict[str, float] = {}
        for summary in summaries:
            route = summary.route
            metrics = aligned.get(route)
            trip_mean = trip_means_by_route.get(route)
            if metrics is None or trip_mean is None or median_trips is None:
                signals[route] = "unavailable"
                continue
            utilization = _percentile_rank(ratios, metrics.rides_per_scheduled_trip)
            utilization_percentiles[route] = utilization
            band = _demand_band(scores.get(route))
            if band == "high_demand" and trip_mean <= median_trips:
                signals[route] = "high_demand_low_scheduled_trips"
            elif utilization >= 75.0 and trip_mean <= median_trips:
                signals[route] = "high_utilization_low_frequency"
            else:
                signals[route] = "none"
        return signals, utilization_percentiles, median_trips

    # ------------------------------------------------------------------
    # Public reads
    # ------------------------------------------------------------------
    def route_summary(
        self,
        route: str,
        *,
        dataset: Any,
        start_date: date | None,
        end_date: date | None,
        metric: MetricLiteral | AnalyticsMetric | None,
    ) -> OptimizationSummaryResponse:
        resolved_dataset, resolved_metric, start, end, meta = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            metric=metric,
        )
        normalized = self._validate_route(route, resolved_dataset)
        demand_response = self._demand_routes(resolved_dataset, start, end)
        scores = self._scores(tuple(demand_response.routes), resolved_metric)
        summary = next(
            (item for item in demand_response.routes if item.route == normalized), None
        )
        score = scores.get(normalized)

        schedule_snapshot = self._schedules.load()
        records = self._schedule_records(schedule_snapshot, normalized, start, end)
        schedule = self._schedule_metrics(
            records, start, end, normalized, schedule_snapshot
        )
        # Gap thresholds use every route with aligned evidence in the same window.
        full_aligned = self._aligned_metrics(
            resolved_dataset, start, end, tuple(demand_response.routes), schedule_snapshot
        )
        aligned = full_aligned.get(normalized)
        signals, _, _ = self._gap_signals(
            tuple(demand_response.routes),
            scores,
            schedule_snapshot,
            start,
            end,
            full_aligned,
        )
        return OptimizationSummaryResponse(
            route=normalized,
            window=self._window(start, end),
            dataset=resolved_dataset.value,  # type: ignore[arg-type]
            metric=resolved_metric.value,  # type: ignore[arg-type]
            status=(
                "ready"
                if summary is not None and schedule.availability == "available"
                else "insufficient_data"
            ),  # type: ignore[arg-type]
            demand=summary,
            demand_score=score,
            demand_band=_demand_band(score),  # type: ignore[arg-type]
            forecast_route_supported=normalized in self._known_routes.routes,
            schedule=schedule,
            service_comparison=self._comparison(aligned),
            service_gap_signal=signals.get(normalized, "unavailable"),  # type: ignore[arg-type]
            assumptions=list(OPTIMIZATION_ASSUMPTIONS),
            limitations=self._limitations(meta),
            schedule_provenance=self._provenance(schedule_snapshot),
            meta=meta,
        )

    def opportunities(
        self,
        *,
        dataset: Any,
        start_date: date | None,
        end_date: date | None,
        metric: MetricLiteral | AnalyticsMetric | None,
        limit: int,
    ) -> OptimizationOpportunitiesResponse:
        if limit < 1 or limit > MAX_LIMIT:
            raise AnalyticsValidationError(f"limit must be between 1 and {MAX_LIMIT}")
        resolved_dataset, resolved_metric, start, end, meta = self._resolve(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
            metric=metric,
        )
        demand_response = self._demand_routes(resolved_dataset, start, end)
        summaries = tuple(demand_response.routes)
        scores = self._scores(summaries, resolved_metric)
        schedule_snapshot = self._schedules.load()
        aligned = self._aligned_metrics(
            resolved_dataset, start, end, summaries, schedule_snapshot
        )
        signals, utilization_percentiles, _ = self._gap_signals(
            summaries, scores, schedule_snapshot, start, end, aligned
        )
        candidate_data: list[dict[str, Any]] = []
        for summary in summaries:
            route = summary.route
            metrics = aligned.get(route)
            if metrics is None:
                continue
            utilization = utilization_percentiles.get(route, 0.0)
            signal = signals.get(route, "unavailable")
            bonus = 10.0 if signal == "high_demand_low_scheduled_trips" else 0.0
            bonus += 5.0 if signal == "high_utilization_low_frequency" else 0.0
            score = min(
                100.0,
                0.5 * scores[route] + 0.5 * utilization + bonus,
            )
            if signal == "high_demand_low_scheduled_trips":
                reason = "High observed demand with below-median scheduled trips on aligned dates."
            elif signal == "high_utilization_low_frequency":
                reason = (
                    "High rides per scheduled trip with below-median scheduled trips on aligned dates."
                )
            else:
                reason = (
                    "Descriptive score from real ridership and aligned scheduled trips; "
                    "no service-gap threshold was met."
                )
            candidate_data.append(
                {
                    "route": route,
                    "opportunity_score": score,
                    "demand_score": scores[route],
                    "demand_band": _demand_band(scores.get(route)),
                    "avg_daily_rides": summary.avg_daily_rides,
                    "avg_scheduled_trips": metrics.avg_scheduled_trips,
                    "rides_per_scheduled_trip": metrics.rides_per_scheduled_trip,
                    "service_gap_signal": signal,
                    "reason": reason,
                }
            )
        candidate_data.sort(
            key=lambda item: (-item["opportunity_score"], item["route"])
        )
        candidates = [
            OptimizationOpportunityResponse(rank=index, **item)
            for index, item in enumerate(candidate_data[:limit], start=1)
        ]
        return OptimizationOpportunitiesResponse(
            window=self._window(start, end),
            dataset=resolved_dataset.value,  # type: ignore[arg-type]
            metric=resolved_metric.value,  # type: ignore[arg-type]
            opportunities=candidates[:limit],
            assumptions=list(OPTIMIZATION_ASSUMPTIONS),
            limitations=self._limitations(meta),
            schedule_provenance=self._provenance(schedule_snapshot),
            meta=meta,
        )

    # ------------------------------------------------------------------
    # Scenario simulation
    # ------------------------------------------------------------------
    @staticmethod
    def _validate_adjustment(request: ScenarioRequest) -> None:
        if (request.frequency_multiplier is None) == (request.trip_delta is None):
            raise AnalyticsValidationError(
                "supply exactly one of frequency_multiplier or trip_delta"
            )
        if request.frequency_multiplier is not None and not math.isfinite(
            request.frequency_multiplier
        ):
            raise AnalyticsValidationError("frequency_multiplier must be finite")
        if request.trip_delta == 0:
            raise AnalyticsValidationError("trip_delta must be non-zero when supplied")
        if (
            request.min_scheduled_trips is not None
            and request.max_scheduled_trips is not None
            and request.min_scheduled_trips > request.max_scheduled_trips
        ):
            raise AnalyticsValidationError(
                "min_scheduled_trips must be on or before max_scheduled_trips"
            )

    def scenario(self, request: ScenarioRequest) -> ScenarioResponse:
        self._validate_adjustment(request)
        resolved_dataset, resolved_metric, start, end, meta = self._resolve(
            dataset=request.dataset,
            start_date=request.start_date,
            end_date=request.end_date,
            metric=request.metric,
        )
        normalized = self._validate_route(request.route, resolved_dataset)
        demand_response = self._demand_routes(resolved_dataset, start, end)
        demand_summary = next(
            (item for item in demand_response.routes if item.route == normalized), None
        )
        schedule_snapshot = self._schedules.load()
        records = self._schedule_records(schedule_snapshot, normalized, start, end)
        baseline = self._schedule_metrics(
            records, start, end, normalized, schedule_snapshot
        )
        aligned = self._aligned_metrics(
            resolved_dataset, start, end, tuple(demand_response.routes), schedule_snapshot
        ).get(normalized)
        assumptions = list(OPTIMIZATION_ASSUMPTIONS)
        unavailable = list(UNAVAILABLE_ESTIMATES)
        if request.frequency_multiplier is not None:
            assumptions.append(
                f"frequency_multiplier={request.frequency_multiplier} scales every aligned "
                "scheduled trip and service-hour value by the same factor."
            )
        else:
            assumptions.append(
                f"trip_delta={request.trip_delta} is added to scheduled trips on every "
                "aligned service date, with service hours scaled by the resulting trip ratio."
            )
        if request.min_scheduled_trips is not None:
            assumptions.append(
                f"Proposed mean scheduled trips must be at least {request.min_scheduled_trips}."
            )
        if request.max_scheduled_trips is not None:
            assumptions.append(
                f"Proposed mean scheduled trips must be at most {request.max_scheduled_trips}."
            )

        if not records:
            return ScenarioResponse(
                route=normalized,
                window=self._window(start, end),
                dataset=resolved_dataset.value,  # type: ignore[arg-type]
                metric=resolved_metric.value,  # type: ignore[arg-type]
                status="insufficient_schedule_data",  # type: ignore[arg-type]
                baseline=ScenarioMetricsResponse(
                    scheduled_trips=None,
                    scheduled_service_hours=None,
                    observation_days=0,
                ),
                proposed=ScenarioMetricsResponse(
                    scheduled_trips=None,
                    scheduled_service_hours=None,
                    observation_days=0,
                ),
                change=ScenarioChangeResponse(),
                demand=demand_summary,
                service_comparison=self._comparison(None),
                assumptions=assumptions,
                limitations=self._limitations(meta),
                unavailable_estimates=unavailable,
                capacity_change=None,
                schedule_provenance=self._provenance(schedule_snapshot),
                meta=meta,
            )

        baseline_trips = sum(item.scheduled_trips for item in records)
        baseline_hours = sum(item.scheduled_service_hours for item in records)
        day_count = len(records)
        if request.frequency_multiplier is not None:
            proposed_trips_total = baseline_trips * request.frequency_multiplier
            proposed_hours_total = baseline_hours * request.frequency_multiplier
        else:
            assert request.trip_delta is not None
            proposed_per_day = tuple(
                item.scheduled_trips + request.trip_delta for item in records
            )
            if any(value <= 0 for value in proposed_per_day):
                raise AnalyticsValidationError(
                    "trip_delta would produce non-positive scheduled trips on an observed date"
                )
            if baseline_trips <= 0 or any(item.scheduled_trips <= 0 for item in records):
                raise AnalyticsValidationError(
                    "trip_delta cannot scale service hours when a baseline date has zero trips"
                )
            proposed_trips_total = sum(proposed_per_day)
            ratio = proposed_trips_total / baseline_trips
            proposed_hours_total = sum(
                item.scheduled_service_hours * ratio for item in records
            )

        proposed_trips_avg = proposed_trips_total / day_count
        proposed_hours_avg = proposed_hours_total / day_count
        baseline_trips_avg = baseline_trips / day_count
        baseline_hours_avg = baseline_hours / day_count
        if (
            request.min_scheduled_trips is not None
            and proposed_trips_avg < request.min_scheduled_trips
        ) or (
            request.max_scheduled_trips is not None
            and proposed_trips_avg > request.max_scheduled_trips
        ):
            raise AnalyticsValidationError(
                "proposed mean scheduled trips violates the supplied constraints"
            )

        trips_abs = proposed_trips_avg - baseline_trips_avg
        hours_abs = proposed_hours_avg - baseline_hours_avg
        trips_pct = (
            (trips_abs / baseline_trips_avg) * 100.0 if baseline_trips_avg > 0 else None
        )
        hours_pct = (
            (hours_abs / baseline_hours_avg) * 100.0 if baseline_hours_avg > 0 else None
        )
        if trips_pct is None:
            unavailable.append(
                "scheduled_trips_pct: null because baseline scheduled trips are zero."
            )
        if hours_pct is None:
            unavailable.append(
                "scheduled_service_hours_pct: null because baseline service hours are zero."
            )
        return ScenarioResponse(
            route=normalized,
            window=self._window(start, end),
            dataset=resolved_dataset.value,  # type: ignore[arg-type]
            metric=resolved_metric.value,  # type: ignore[arg-type]
            status="simulated",  # type: ignore[arg-type]
            baseline=ScenarioMetricsResponse(
                scheduled_trips=baseline_trips_avg,
                scheduled_service_hours=baseline_hours_avg,
                observation_days=day_count,
            ),
            proposed=ScenarioMetricsResponse(
                scheduled_trips=proposed_trips_avg,
                scheduled_service_hours=proposed_hours_avg,
                observation_days=day_count,
            ),
            change=ScenarioChangeResponse(
                scheduled_trips_abs=trips_abs,
                scheduled_trips_pct=trips_pct,
                scheduled_service_hours_abs=hours_abs,
                scheduled_service_hours_pct=hours_pct,
            ),
            demand=demand_summary,
            service_comparison=self._comparison(aligned),
            assumptions=assumptions,
            limitations=self._limitations(meta),
            unavailable_estimates=unavailable,
            capacity_change=None,
            schedule_provenance=self._provenance(schedule_snapshot),
            meta=meta,
        )
=======
"""Schedule Optimization Service for RouteRanker."""

from __future__ import annotations

import logging
from typing import Optional

from app.core.database import db
from app.schemas.optimization import (
    OperationalMetricComparisonModel,
    OptimizationSimulateRequest,
    OptimizationSimulateResponse,
)
from ml.optimization import ScheduleSimulator, SimulationScenarioRequest

logger = logging.getLogger(__name__)


class OptimizationService:
    """Simulates schedule scenarios, frequency changes, and vehicle requirements."""

    @staticmethod
    def simulate(req: OptimizationSimulateRequest) -> OptimizationSimulateResponse:
        """Run scenario simulation for the specified route."""
        df = db.get_table("route_features")
        simulator = ScheduleSimulator(df)

        domain_req = SimulationScenarioRequest(
            route_id=req.route_id,
            scenario_name=req.scenario_name,
            frequency_multiplier=req.frequency_multiplier,
            target_headway_min=req.target_headway_min,
            stop_consolidation_pct=req.stop_consolidation_pct,
            span_extension_hours=req.span_extension_hours,
            layover_ratio=req.layover_ratio,
        )

        res = simulator.simulate(domain_req)

        comparisons = [
            OperationalMetricComparisonModel(
                metric_name=c.metric_name,
                baseline_value=c.baseline_value,
                simulated_value=c.simulated_value,
                absolute_change=c.absolute_change,
                percentage_change=c.percentage_change,
                unit=c.unit,
            )
            for c in res.comparisons
        ]

        return OptimizationSimulateResponse(
            route_id=res.route_id,
            route_short_name=res.route_short_name,
            scenario_name=res.scenario_name,
            baseline_trips=res.baseline_trips,
            simulated_trips=res.simulated_trips,
            baseline_headway_min=res.baseline_headway_min,
            simulated_headway_min=res.simulated_headway_min,
            baseline_trip_duration_min=res.baseline_trip_duration_min,
            simulated_trip_duration_min=res.simulated_trip_duration_min,
            baseline_vehicles_required=res.baseline_vehicles_required,
            simulated_vehicles_required=res.simulated_vehicles_required,
            baseline_vehicle_hours=res.baseline_vehicle_hours,
            simulated_vehicle_hours=res.simulated_vehicle_hours,
            baseline_vehicle_km=res.baseline_vehicle_km,
            simulated_vehicle_km=res.simulated_vehicle_km,
            baseline_speed_kmh=res.baseline_speed_kmh,
            simulated_speed_kmh=res.simulated_speed_kmh,
            comparisons=comparisons,
            schedule_derived_notes=res.schedule_derived_notes,
        )

>>>>>>> origin/kishore
