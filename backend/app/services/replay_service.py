"""Process-local historical CTA ridership replay sessions.

This service adds playback state on top of the existing Phase 3 analytics
service. It never reads bus GPS, generates passenger counts, labels daily rides
as hourly, imputes missing values, interpolates, or zero-fills observations.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from threading import RLock
from uuid import uuid4

from ..core.config import Settings
from ..schemas.analytics import WindowResponse
from ..schemas.replay import (
    ReplayComparisonRequest,
    ReplayComparisonResponse,
    ReplayControlRequest,
    ReplayFrameResponse,
    ReplayNetworkFrameResponse,
    ReplayRouteFrameResponse,
    ReplaySessionCreateRequest,
    ReplaySessionStateResponse,
    ReplayStatisticsResponse,
    ReplayStatusLiteral,
)
from .analytics_common import (
    AnalyticsDataset,
    AnalyticsMetric,
    AnalyticsValidationError,
    normalize_routes,
    parse_dataset,
    parse_metric,
)
from .analytics_metrics import calendar_dates
from .analytics_repository import CtaAnalyticsRepository
from .analytics_service import AnalyticsService

MAX_REPLAY_SESSIONS = 64
MAX_ADVANCE_STEPS = 10000

REPLAY_LIMITATIONS: tuple[str, ...] = (
    "Replay advances over calendar dates only; daily ridership is never labelled hourly.",
    "No bus GPS positions, synthetic passenger counts, imputation, interpolation, or zero-fill is used.",
    "Replay sessions are process-local and are not persisted between backend restarts.",
    "The backend does not run a timer; clients advance playback through the control endpoint.",
)


class ReplaySessionNotFoundError(Exception):
    """Raised when a session identifier is unknown or has been evicted."""


class ReplayStateError(AnalyticsValidationError):
    """Raised when a control action is invalid for the current session state."""


@dataclass
class _ReplaySession:
    session_id: str
    dataset: AnalyticsDataset
    start: date
    end: date
    timeline: tuple[date, ...]
    requested_routes: tuple[str, ...]
    metric: AnalyticsMetric
    speed: float
    created_at: datetime
    updated_at: datetime
    status: ReplayStatusLiteral = "idle"
    position: int = 0

    @property
    def current_date(self) -> date | None:
        if not self.timeline or not 0 <= self.position < len(self.timeline):
            return None
        return self.timeline[self.position]


class ReplayService:
    """Create, control, and read bounded replay sessions."""

    def __init__(self, settings: Settings, analytics: AnalyticsService) -> None:
        if settings.analytics_max_points < 1:
            raise AnalyticsValidationError("analytics_max_points must be at least 1")
        self._settings = settings
        self._analytics = analytics
        self._repository = CtaAnalyticsRepository(settings)
        self._sessions: OrderedDict[str, _ReplaySession] = OrderedDict()
        self._lock = RLock()

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------
    def create_session(self, request: ReplaySessionCreateRequest) -> ReplaySessionStateResponse:
        dataset = parse_dataset(request.dataset)
        metric = parse_metric(request.metric)
        routes = normalize_routes(
            request.routes, max_routes=self._settings.analytics_max_routes
        )
        start_date = request.date or request.start_date
        end_date = request.date or request.end_date
        if start_date is not None and end_date is not None and start_date > end_date:
            raise AnalyticsValidationError("start_date must be on or before end_date")

        # Phase 3 resolves defaults, enforces dataset windows, and fails closed
        # on duplicate or invalid source rows before a session is created.
        probe = self._analytics.network_summary(
            dataset=dataset,
            start_date=start_date,
            end_date=end_date,
        )
        start = probe.meta.coverage_start
        end = probe.meta.coverage_end
        timeline = calendar_dates(start, end)
        if len(timeline) > self._settings.analytics_max_points:
            raise AnalyticsValidationError(
                f"replay window exceeds the {self._settings.analytics_max_points}-date limit"
            )
        if routes:
            self._analytics.routes(
                dataset=dataset,
                start_date=start,
                end_date=end,
                routes=routes,
                min_observation_days=1,
            )

        now = datetime.now(timezone.utc)
        session = _ReplaySession(
            session_id=str(uuid4()),
            dataset=dataset,
            start=start,
            end=end,
            timeline=timeline,
            requested_routes=routes,
            metric=metric,
            speed=request.speed,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            while len(self._sessions) >= MAX_REPLAY_SESSIONS:
                self._sessions.popitem(last=False)
            self._sessions[session.session_id] = session
            self._sessions.move_to_end(session.session_id)
        return self.state(session.session_id)

    def state(self, session_id: str) -> ReplaySessionStateResponse:
        with self._lock:
            session = self._get(session_id)
            snapshot = (
                session.dataset,
                session.start,
                session.end,
                session.timeline,
                session.requested_routes,
                session.metric,
                session.speed,
                session.created_at,
                session.updated_at,
                session.status,
                session.position,
            )
        dataset, start, end, timeline, routes, metric, speed, created, updated, status, position = snapshot
        meta = self._analytics.network_summary(
            dataset=dataset, start_date=start, end_date=end
        ).meta
        return ReplaySessionStateResponse(
            session_id=session_id,
            status=status,
            dataset=dataset.value,  # type: ignore[arg-type]
            window=WindowResponse(start=start, end=end),
            routes=list(routes),
            metric=metric.value,  # type: ignore[arg-type]
            speed=speed,  # type: ignore[arg-type]
            position=position,
            timeline_length=len(timeline),
            current_date=timeline[position] if 0 <= position < len(timeline) else None,
            created_at=created,
            updated_at=updated,
            limitations=[*meta.limitations, *REPLAY_LIMITATIONS],
            meta=meta,
        )

    def control(
        self, session_id: str, request: ReplayControlRequest
    ) -> ReplaySessionStateResponse:
        with self._lock:
            session = self._get(session_id)
            now = datetime.now(timezone.utc)
            action = request.action

            if action == "start":
                if session.status == "completed":
                    session.position = 0
                session.status = "playing"
            elif action == "pause":
                if session.status != "playing":
                    raise ReplayStateError("only a playing session can be paused")
                session.status = "paused"
            elif action == "resume":
                if session.status != "paused":
                    raise ReplayStateError("only a paused session can be resumed")
                session.status = "playing"
            elif action == "reset":
                session.status = "idle"
                session.position = 0
            elif action == "seek":
                assert request.date is not None
                if request.date not in session.timeline:
                    raise AnalyticsValidationError(
                        "seek date must be inside the replay session window"
                    )
                session.position = session.timeline.index(request.date)
                if session.status == "completed":
                    session.status = "paused"
            elif action == "speed":
                assert request.speed is not None
                session.speed = request.speed
            elif action == "advance":
                if session.status != "playing":
                    raise ReplayStateError("only a playing session can be advanced")
                steps = 1 if request.steps is None else request.steps
                if steps > MAX_ADVANCE_STEPS:
                    raise AnalyticsValidationError(
                        f"steps must be between 0 and {MAX_ADVANCE_STEPS}"
                    )
                advanced = 0 if steps == 0 else max(1, math.ceil(steps * session.speed))
                last = len(session.timeline) - 1
                session.position = min(last, session.position + advanced)
                if session.position >= last:
                    session.status = "completed"
            else:  # pragma: no cover - protected by strict Literal validation
                raise AnalyticsValidationError("unsupported replay action")

            session.updated_at = now
            self._sessions.move_to_end(session_id)
        return self.state(session_id)

    # ------------------------------------------------------------------
    # Replay reads
    # ------------------------------------------------------------------
    def frame(
        self, session_id: str, selected_date: date | None = None
    ) -> ReplayFrameResponse:
        with self._lock:
            session = self._get(session_id)
            dataset = session.dataset
            routes = session.requested_routes
            status = session.status
            timeline = session.timeline
        target = session.current_date if selected_date is None else selected_date
        if target is None or target not in timeline:
            raise AnalyticsValidationError(
                "selected date must be inside the replay session window"
            )
        position = timeline.index(target)

        route_response = self._analytics.routes(
            dataset=dataset,
            start_date=target,
            end_date=target,
            routes=routes,
            min_observation_days=1,
        )
        network_response = self._analytics.network_summary(
            dataset=dataset, start_date=target, end_date=target
        )
        observed_network = network_response.meta.row_count > 0
        network = (
            ReplayNetworkFrameResponse(
                network_total_rides=network_response.network_total_rides,
                avg_daily_network_rides=network_response.avg_daily_network_rides,
                observed_days=network_response.observed_days,
                route_count=network_response.route_count,
                latest_date=network_response.latest_date,
            )
            if observed_network
            else None
        )

        by_route = {item.route: item for item in route_response.routes}
        route_frames: list[ReplayRouteFrameResponse] = []
        missing_routes: list[str] = []
        if routes:
            unknown = {
                item.route
                for item in route_response.meta.excluded_routes
                if item.reason == "unknown_route"
            }
            for route in routes:
                summary = by_route.get(route)
                if summary is not None:
                    route_frames.append(
                        ReplayRouteFrameResponse(
                            route=route,
                            rides=summary.total_rides,
                            avg_daily_rides=summary.avg_daily_rides,
                            observed=True,
                            reason=None,
                        )
                    )
                    continue
                missing_routes.append(route)
                route_frames.append(
                    ReplayRouteFrameResponse(
                        route=route,
                        rides=None,
                        avg_daily_rides=None,
                        observed=False,
                        reason="unknown_route" if route in unknown else "no_observation_on_date",
                    )
                )
        else:
            for summary in route_response.routes:
                route_frames.append(
                    ReplayRouteFrameResponse(
                        route=summary.route,
                        rides=summary.total_rides,
                        avg_daily_rides=summary.avg_daily_rides,
                        observed=True,
                        reason=None,
                    )
                )

        return ReplayFrameResponse(
            session_id=session_id,
            date=target,
            position=position,
            session_status=status,
            missing_date=not observed_network,
            network=network,
            routes=route_frames,
            missing_routes=missing_routes,
            limitations=[*route_response.meta.limitations, *REPLAY_LIMITATIONS],
            meta=route_response.meta,
        )

    def statistics(self, session_id: str) -> ReplayStatisticsResponse:
        with self._lock:
            session = self._get(session_id)
            dataset = session.dataset
            start = session.start
            end = session.end
            timeline = session.timeline
            routes = session.requested_routes
        route_response = self._analytics.routes(
            dataset=dataset,
            start_date=start,
            end_date=end,
            routes=routes,
            min_observation_days=1,
        )
        network_response = self._analytics.network_summary(
            dataset=dataset, start_date=start, end_date=end
        )
        snapshot = self._repository.load(dataset)
        route_filter = set(routes)
        observed_dates = {
            day
            for day, observations in snapshot.by_date.items()
            if start <= day <= end
            and (not route_filter or any(item.route in route_filter for item in observations))
        }
        missing_dates = [day for day in timeline if day not in observed_dates]
        return ReplayStatisticsResponse(
            session_id=session_id,
            window=WindowResponse(start=start, end=end),
            routes=route_response,  # type: ignore[arg-type]
            network=network_response,  # type: ignore[arg-type]
            missing_dates=missing_dates,
            limitations=[*network_response.meta.limitations, *REPLAY_LIMITATIONS],
        )

    def compare(self, request: ReplayComparisonRequest) -> ReplayComparisonResponse:
        dataset = parse_dataset(request.dataset)
        metric = parse_metric(request.metric)
        routes = normalize_routes(
            request.routes, max_routes=self._settings.analytics_max_routes
        )
        if request.current_start_date > request.current_end_date:
            raise AnalyticsValidationError("current_start_date must be on or before current_end_date")
        if request.baseline_start_date > request.baseline_end_date:
            raise AnalyticsValidationError("baseline_start_date must be on or before baseline_end_date")
        if request.baseline_end_date >= request.current_start_date:
            raise AnalyticsValidationError("baseline window must end before the current window starts")

        comparison = self._analytics.compare_routes(
            dataset=dataset,
            start_date=request.current_start_date,
            end_date=request.current_end_date,
            baseline_start_date=request.baseline_start_date,
            baseline_end_date=request.baseline_end_date,
            routes=routes,
            metric=metric,
            granularity=request.granularity,
        )
        current_network = self._analytics.network_summary(
            dataset=dataset,
            start_date=request.current_start_date,
            end_date=request.current_end_date,
        )
        baseline_network = self._analytics.network_summary(
            dataset=dataset,
            start_date=request.baseline_start_date,
            end_date=request.baseline_end_date,
        )
        return ReplayComparisonResponse(
            dataset=dataset.value,  # type: ignore[arg-type]
            metric=metric.value,  # type: ignore[arg-type]
            current_window=comparison.current_window,
            baseline_window=WindowResponse(
                start=request.baseline_start_date,
                end=request.baseline_end_date,
            ),
            routes=comparison,
            network_current=current_network,
            network_baseline=baseline_network,
            limitations=[*comparison.meta.limitations, *REPLAY_LIMITATIONS],
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _get(self, session_id: str) -> _ReplaySession:
        session = self._sessions.get(session_id)
        if session is None:
            raise ReplaySessionNotFoundError("replay session was not found")
        return session
