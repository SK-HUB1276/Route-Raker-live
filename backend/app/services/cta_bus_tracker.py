"""Server-side CTA Bus Tracker v3 connector for vehicles and predictions.

This module is the only place that contacts CTA Bus Tracker. The API key is
read from backend configuration, is sent only in the upstream request, and is
never included in logs, cache entries, or API responses.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Generic, Literal, Mapping, Sequence, TypeVar
from zoneinfo import ZoneInfo

import httpx

from ..core.config import (
    CTA_BUS_TRACKER_API_KEY_ENV,
    DEFAULT_CTA_TRACKER_BASE_URL,
    Settings,
)

logger = logging.getLogger(__name__)

SOURCE_NAME = "cta_bus_tracker_v3"
MAX_IDS_PER_REQUEST = 10
MAX_PREDICTION_TOP = 50
CHICAGO_TZ = ZoneInfo("America/Chicago")

ROUTE_RE = re.compile(r"^[A-Za-z0-9]{1,10}$")
STOP_RE = re.compile(r"^[0-9]{1,10}$")
DIRECTION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .'\/-]{0,63}$")
_KEY_QUERY_RE = re.compile(r"([?&]key=)[^&\s]+", re.IGNORECASE)

T = TypeVar("T")


def _redact_key(value: Any) -> Any:
    """Redact Bus Tracker keys from log arguments without altering other text."""
    if isinstance(value, str):
        return _KEY_QUERY_RE.sub(r"\1[REDACTED]", value)
    return value


class _TrackerLogRedactionFilter(logging.Filter):
    """Prevent the upstream API key from appearing in transport logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact_key(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {key: _redact_key(value) for key, value in record.args.items()}
            else:
                record.args = tuple(_redact_key(value) for value in record.args)
        return True


_httpx_logger = logging.getLogger("httpx")
if not any(
    isinstance(item, _TrackerLogRedactionFilter) for item in _httpx_logger.filters
):
    _httpx_logger.addFilter(_TrackerLogRedactionFilter())


class TrackerError(RuntimeError):
    """Base class for CTA Bus Tracker connector failures."""


class TrackerConfigurationError(TrackerError):
    """Raised when the connector is not safely configured."""


class TrackerAuthError(TrackerError):
    """Raised when CTA rejects the configured API key."""


class TrackerRateLimitError(TrackerError):
    """Raised when CTA reports that the daily transaction limit is exceeded."""


class TrackerNotFoundError(TrackerError):
    """Raised when CTA reports no data for the requested route or stop."""


class TrackerValidationError(TrackerError):
    """Raised for invalid internal inputs or CTA parameter rejections."""


class TrackerTimeoutError(TrackerError):
    """Raised when CTA does not respond within the configured timeout."""


class TrackerUnavailableError(TrackerError):
    """Raised when CTA is unavailable or returns an upstream failure."""


class TrackerResponseError(TrackerError):
    """Raised when CTA returns a malformed or unnormalizable response."""


@dataclass(frozen=True)
class TrackerRoute:
    route: str
    name: str
    color: str
    display_route: str


@dataclass(frozen=True)
class TrackerDirection:
    id: str
    name: str


@dataclass(frozen=True)
class TrackerStop:
    stop_id: str
    name: str
    latitude: float
    longitude: float
    detour_added: tuple[str, ...]
    detour_removed: tuple[str, ...]
    ada: bool | None


@dataclass(frozen=True)
class TrackerVehicle:
    vehicle_id: str
    route: str
    destination: str
    latitude: float
    longitude: float
    heading: int | None
    pattern_id: int | None
    source_timestamp: datetime | None
    location_status: Literal["fresh", "stale", "unknown"]
    location_age_seconds: int | None
    is_live: bool
    delayed: bool
    speed_mph: int | None
    passenger_load: str | None
    zone: str | None


@dataclass(frozen=True)
class TrackerPrediction:
    stop_id: str
    stop_name: str
    vehicle_id: str
    route: str
    direction: str
    destination: str
    prediction_type: Literal["A", "D"]
    predicted_timestamp: datetime
    generated_timestamp: datetime
    minutes: float | None
    delayed: bool
    dynamic_action: int | None
    is_canceled: bool
    status: Literal["fresh", "stale"]
    age_seconds: int
    passenger_load: str | None


@dataclass(frozen=True)
class TrackerSnapshot(Generic[T]):
    source: str
    status: Literal["ok", "empty"]
    fetched_at: datetime
    source_timestamp: datetime | None
    freshness_status: Literal["fresh", "stale", "unknown"]
    freshness_age_seconds: int | None
    freshness_threshold_seconds: int
    served_from_cache: bool
    cache_age_seconds: float
    is_live: bool
    items: tuple[T, ...]


def _require_utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def normalize_route_id(raw: Any) -> str:
    """Normalize whitespace while preserving the documented route designator."""
    if not isinstance(raw, str):
        raise ValueError("route must be a string")
    value = raw.strip()
    if not ROUTE_RE.fullmatch(value):
        raise ValueError("route must be an alphanumeric designator")
    return value


def normalize_stop_id(raw: Any) -> str:
    """Validate a CTA stop identifier as a numeric string."""
    if not isinstance(raw, str):
        raise ValueError("stop_id must be a string")
    value = raw.strip()
    if not STOP_RE.fullmatch(value):
        raise ValueError("stop_id must be numeric")
    return value


def normalize_direction(raw: Any) -> str:
    """Validate a CTA direction id used by getdirections/getstops."""
    if not isinstance(raw, str):
        raise ValueError("direction must be a string")
    value = raw.strip()
    if not DIRECTION_RE.fullmatch(value):
        raise ValueError("direction must be a short alphanumeric label")
    return value


def normalize_identifier_list(
    values: str | Sequence[str] | None,
    normalizer: Any,
    label: str,
) -> tuple[str, ...]:
    """Accept repeated or comma-separated identifiers and enforce the CTA cap."""
    if values is None:
        return ()
    parts: list[str] = []
    if isinstance(values, str):
        parts.extend(values.split(","))
    else:
        for value in values:
            parts.extend(str(value).split(","))

    normalized: list[str] = []
    for part in parts:
        item = part.strip()
        if not item:
            continue
        value = normalizer(item)
        if value not in normalized:
            normalized.append(value)

    if not normalized:
        raise ValueError(f"at least one {label} is required")
    if len(normalized) > MAX_IDS_PER_REQUEST:
        raise ValueError(
            f"CTA Bus Tracker accepts at most {MAX_IDS_PER_REQUEST} {label} identifiers per request"
        )
    return tuple(normalized)


def _normalize_ids_or_error(
    values: str | Sequence[str] | None,
    normalizer: Any,
    label: str,
) -> tuple[str, ...]:
    """Convert public input errors into connector-level validation errors."""
    try:
        return normalize_identifier_list(values, normalizer, label)
    except ValueError as exc:
        raise TrackerValidationError(str(exc)) from exc


def parse_ct_timestamp(raw: Any) -> datetime:
    """Parse a CTA local timestamp into an aware UTC datetime."""
    if not isinstance(raw, str):
        raise ValueError("CTA timestamp must be a string")
    text = raw.strip()
    for pattern in ("%Y%m%d %H:%M:%S", "%Y%m%d %H:%M"):
        try:
            naive = datetime.strptime(text, pattern)
        except ValueError:
            continue
        return naive.replace(tzinfo=CHICAGO_TZ).astimezone(timezone.utc)
    raise ValueError("CTA timestamp must use YYYYMMDD HH:MM[:SS]")


def _age_status(
    source_timestamp: datetime | None,
    now: datetime,
    threshold_seconds: int,
) -> tuple[Literal["fresh", "stale", "unknown"], int | None]:
    if source_timestamp is None:
        return "unknown", None
    age = max(0, int((now - source_timestamp).total_seconds()))
    if age <= threshold_seconds:
        return "fresh", age
    return "stale", age


def _aggregate_freshness(
    statuses: Sequence[Literal["fresh", "stale", "unknown"]],
    ages: Sequence[int | None],
) -> tuple[Literal["fresh", "stale", "unknown"], int | None]:
    """Report the least reassuring status present in a snapshot."""
    if not statuses:
        return "unknown", None
    if "stale" in statuses:
        known_ages = [age for age in ages if age is not None]
        return "stale", max(known_ages) if known_ages else None
    if "unknown" in statuses:
        return "unknown", None
    known_ages = [age for age in ages if age is not None]
    return "fresh", max(known_ages) if known_ages else None


def _snapshot_is_live(
    kind: Any,
    status: Literal["ok", "empty"],
    freshness_status: Literal["fresh", "stale", "unknown"],
    items: Sequence[Any],
) -> bool:
    """Claim live provenance only for fresh real-time vehicle or prediction data."""
    if kind not in {"vehicles", "predictions"}:
        return False
    if status != "ok" or freshness_status != "fresh" or not items:
        return False
    if kind == "vehicles":
        return all(getattr(item, "is_live", False) is True for item in items)
    return all(getattr(item, "status", None) == "fresh" for item in items)


def _is_retryable_tracker_error(error: TrackerError) -> bool:
    """Retry only transient upstream failures; never retry auth or rate limits."""
    return isinstance(error, (TrackerTimeoutError, TrackerUnavailableError))


def _require_text(row: Mapping[str, Any], key: str, label: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} is missing {key}")
    return value.strip()


def _optional_text(row: Mapping[str, Any], key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_float(value: Any, label: str, *, minimum: float, maximum: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be numeric") from exc
    if not -1e30 < number < 1e30 or not minimum <= number <= maximum:
        raise ValueError(f"{label} is outside the accepted range")
    return number


def _as_int(value: Any, label: str, *, minimum: int, maximum: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be an integer") from exc
    if not minimum <= number <= maximum:
        raise ValueError(f"{label} is outside the accepted range")
    return number


def _prediction_minutes(value: Any) -> float | None:
    """Normalize CTA countdown values, including the literal 'DUE'."""
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() == "due":
        return 0.0
    return _as_float(text, "minutes", minimum=0.0, maximum=1e4)


def _as_bool(value: Any, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no", ""}:
        return False
    raise ValueError("boolean value is invalid")


def _as_string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    items = value if isinstance(value, list) else [value]
    return tuple(str(item).strip() for item in items if str(item).strip())


def _list_field(root: Mapping[str, Any], key: str, label: str) -> list[Any]:
    value = root.get(key)
    if value is None:
        return []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return value
    raise TrackerResponseError(f"CTA {label} field must be an array")


def _error_messages(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    messages: list[str] = []
    for item in items:
        if isinstance(item, Mapping):
            message = item.get("msg") or item.get("message")
        elif isinstance(item, str):
            message = item
        else:
            message = None
        if message is not None and str(message).strip():
            messages.append(str(message).strip())
    return messages or ["CTA Bus Tracker returned an error"]


def _error_from_messages(messages: list[str]) -> TrackerError:
    joined = " ".join(messages).lower()
    if "api access key" in joined or "no api access" in joined:
        return TrackerAuthError("CTA Bus Tracker rejected the configured API key")
    if "transaction limit" in joined:
        return TrackerRateLimitError("CTA Bus Tracker daily transaction limit exceeded")
    if "no data found" in joined:
        return TrackerNotFoundError("CTA Bus Tracker found no data for the requested parameters")
    if "invalid parameter" in joined:
        return TrackerValidationError("CTA Bus Tracker rejected a request parameter")
    if "internal server error" in joined or "unable to complete" in joined:
        return TrackerUnavailableError("CTA Bus Tracker is unavailable")
    return TrackerUnavailableError("CTA Bus Tracker returned an error")


def _error_from_status(status_code: int) -> TrackerError:
    if status_code in {401, 403}:
        return TrackerAuthError("CTA Bus Tracker rejected the configured API key")
    if status_code == 429:
        return TrackerRateLimitError("CTA Bus Tracker daily transaction limit exceeded")
    if status_code >= 500:
        return TrackerUnavailableError("CTA Bus Tracker is unavailable")
    return TrackerUnavailableError(f"CTA Bus Tracker returned HTTP {status_code}")


def _response_root(payload: Any, operation: str) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        raise TrackerResponseError(f"CTA {operation} response must be a JSON object")
    root = payload.get("bustime-response")
    if not isinstance(root, Mapping):
        raise TrackerResponseError(f"CTA {operation} response is missing bustime-response")
    if root.get("error"):
        raise _error_from_messages(_error_messages(root["error"]))
    return root


class CtaBusTrackerService:
    """Retrieve and normalize CTA Bus Tracker v3 data with server-side caching."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self._validate_settings()
        if client is None:
            client = httpx.Client(timeout=httpx.Timeout(settings.cta_tracker_timeout_seconds))
        self._client = client
        self._owns_client = client is None
        self._lock = threading.RLock()
        self._cache: dict[tuple[Any, ...], TrackerSnapshot[Any]] = {}
        self._last_request_monotonic: float | None = None

    def _validate_settings(self) -> None:
        if self.settings.cta_tracker_base_url != DEFAULT_CTA_TRACKER_BASE_URL:
            raise TrackerConfigurationError(
                "only the approved CTA Bus Tracker v3 base URL is allowed"
            )

    def _throttle(self) -> None:
        interval = self.settings.cta_tracker_min_request_interval_seconds
        if interval <= 0:
            return
        current = time.monotonic()
        if self._last_request_monotonic is not None:
            remaining = interval - (current - self._last_request_monotonic)
            if remaining > 0:
                time.sleep(remaining)
        self._last_request_monotonic = time.monotonic()

    def _request(
        self, operation: str, params: Mapping[str, str], now: datetime
    ) -> Mapping[str, Any]:
        key = self.settings.cta_bus_tracker_api_key
        if not key:
            raise TrackerConfigurationError(
                f"{CTA_BUS_TRACKER_API_KEY_ENV} is not configured in the backend environment"
            )

        request_params: dict[str, str] = {"key": key, "format": "json"}
        request_params.update(params)

        attempts = max(1, self.settings.cta_tracker_retries + 1)
        url = f"{self.settings.cta_tracker_base_url}/{operation}"
        error: TrackerError | None = None

        for attempt in range(attempts):
            self._throttle()
            try:
                response = self._client.get(
                    url,
                    params=request_params,
                    timeout=self.settings.cta_tracker_timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
                return _response_root(payload, operation)
            except httpx.TimeoutException as exc:
                error = TrackerTimeoutError("CTA Bus Tracker request timed out")
                error.__cause__ = exc
            except httpx.HTTPStatusError as exc:
                error = _error_from_status(exc.response.status_code)
                error.__cause__ = exc
                if exc.response.status_code < 500:
                    raise error from exc
            except httpx.TransportError as exc:
                error = TrackerUnavailableError("CTA Bus Tracker network request failed")
                error.__cause__ = exc
            except ValueError as exc:
                raise TrackerResponseError("CTA Bus Tracker returned invalid JSON") from exc
            except TrackerError as exc:
                error = exc

            if attempt + 1 >= attempts or not _is_retryable_tracker_error(error):
                raise error

            time.sleep(self.settings.cta_tracker_retry_backoff_seconds)

        raise error  # pragma: no cover - the loop always returns or raises

    def _apply_current_freshness(
        self, cache_key: tuple[Any, ...], snapshot: TrackerSnapshot[Any], now: datetime
    ) -> TrackerSnapshot[Any]:
        """Recompute freshness at serve time so cached rows cannot turn live-to-stale silently."""
        kind = cache_key[0] if cache_key else None
        if kind == "vehicles":
            threshold = self.settings.cta_tracker_vehicle_stale_seconds
            items: list[Any] = []
            statuses: list[Literal["fresh", "stale", "unknown"]] = []
            ages: list[int | None] = []
            for item in snapshot.items:
                status, age = _age_status(
                    getattr(item, "source_timestamp", None), now, threshold
                )
                statuses.append(status)
                ages.append(age)
                items.append(
                    replace(
                        item,
                        location_status=status,
                        location_age_seconds=age,
                        is_live=status == "fresh",
                    )
                )
            freshness_status, freshness_age = _aggregate_freshness(statuses, ages)
            return replace(
                snapshot,
                items=tuple(items),
                freshness_status=freshness_status,
                freshness_age_seconds=freshness_age,
                is_live=_snapshot_is_live(
                    "vehicles", snapshot.status, freshness_status, items
                ),
            )
        if kind == "predictions":
            threshold = self.settings.cta_tracker_prediction_stale_seconds
            items = []
            statuses = []
            ages = []
            for item in snapshot.items:
                status, age = _age_status(
                    getattr(item, "generated_timestamp", None), now, threshold
                )
                statuses.append(status)
                ages.append(age)
                items.append(replace(item, status=status, age_seconds=age))
            freshness_status, freshness_age = _aggregate_freshness(statuses, ages)
            return replace(
                snapshot,
                items=tuple(items),
                freshness_status=freshness_status,
                freshness_age_seconds=freshness_age,
                is_live=_snapshot_is_live(
                    "predictions", snapshot.status, freshness_status, items
                ),
            )
        return snapshot

    def _cached(
        self, cache_key: tuple[Any, ...], ttl_seconds: int, now: datetime
    ) -> TrackerSnapshot[Any] | None:
        snapshot = self._cache.get(cache_key)
        if snapshot is None:
            return None
        age = (now - snapshot.fetched_at).total_seconds()
        if age > ttl_seconds:
            return None
        current = self._apply_current_freshness(cache_key, snapshot, now)
        return replace(current, served_from_cache=True, cache_age_seconds=max(0.0, age))

    def _store(
        self,
        cache_key: tuple[Any, ...],
        fetched_at: datetime,
        items: tuple[Any, ...],
        source_timestamp: datetime | None,
        threshold_seconds: int,
        freshness_status: Literal["fresh", "stale", "unknown"] | None = None,
        freshness_age_seconds: int | None = None,
    ) -> TrackerSnapshot[Any]:
        computed_status, computed_age = _age_status(
            source_timestamp, fetched_at, threshold_seconds
        )
        status: Literal["ok", "empty"] = "ok" if items else "empty"
        snapshot_status = computed_status if freshness_status is None else freshness_status
        snapshot = TrackerSnapshot(
            source=SOURCE_NAME,
            status=status,
            fetched_at=fetched_at,
            source_timestamp=source_timestamp,
            freshness_status=snapshot_status,
            freshness_age_seconds=computed_age if freshness_status is None else freshness_age_seconds,
            freshness_threshold_seconds=threshold_seconds,
            served_from_cache=False,
            cache_age_seconds=0.0,
            is_live=_snapshot_is_live(
                cache_key[0] if cache_key else None, status, snapshot_status, items
            ),
            items=items,
        )
        self._cache[cache_key] = snapshot
        return snapshot

    def get_routes(self, now: datetime | None = None) -> TrackerSnapshot[TrackerRoute]:
        current = _require_utc(now)
        cache_key = ("routes",)
        cached = self._cached(
            cache_key, self.settings.cta_tracker_reference_cache_ttl_seconds, current
        )
        if cached is not None:
            return cached

        root = self._request("getroutes", {}, current)
        try:
            routes: list[TrackerRoute] = []
            seen: set[str] = set()
            for row in _list_field(root, "routes", "getroutes"):
                if not isinstance(row, Mapping):
                    raise ValueError("route must be an object")
                route = _require_text(row, "rt", "route")
                if route in seen:
                    raise ValueError("duplicate route identifier")
                seen.add(route)
                routes.append(
                    TrackerRoute(
                        route=route,
                        name=_optional_text(row, "rtnm") or route,
                        color=_optional_text(row, "rtclr") or "",
                        display_route=_optional_text(row, "rtdd") or route,
                    )
                )
        except ValueError as exc:
            raise TrackerResponseError("CTA returned invalid route data") from exc

        return self._store(
            cache_key, current, tuple(routes), None, self.settings.cta_tracker_vehicle_stale_seconds
        )

    def get_directions(
        self, route: str, now: datetime | None = None
    ) -> TrackerSnapshot[TrackerDirection]:
        normalized_route = normalize_route_id(route)
        current = _require_utc(now)
        cache_key = ("directions", normalized_route)
        cached = self._cached(
            cache_key, self.settings.cta_tracker_reference_cache_ttl_seconds, current
        )
        if cached is not None:
            return cached

        root = self._request("getdirections", {"rt": normalized_route}, current)
        try:
            directions: list[TrackerDirection] = []
            seen: set[str] = set()
            for row in _list_field(root, "directions", "getdirections"):
                if not isinstance(row, Mapping):
                    raise ValueError("direction must be an object")
                direction_id = _require_text(row, "id", "direction")
                if direction_id in seen:
                    raise ValueError("duplicate direction identifier")
                seen.add(direction_id)
                directions.append(
                    TrackerDirection(
                        id=direction_id,
                        name=_optional_text(row, "name") or direction_id,
                    )
                )
        except ValueError as exc:
            raise TrackerResponseError("CTA returned invalid direction data") from exc

        return self._store(
            cache_key, current, tuple(directions), None, self.settings.cta_tracker_vehicle_stale_seconds
        )

    def _parse_stops(self, rows: list[Any]) -> tuple[TrackerStop, ...]:
        stops: list[TrackerStop] = []
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, Mapping):
                raise ValueError("stop must be an object")
            stop_id = _require_text(row, "stpid", "stop")
            if stop_id in seen:
                raise ValueError("duplicate stop identifier")
            seen.add(stop_id)
            stops.append(
                TrackerStop(
                    stop_id=stop_id,
                    name=_require_text(row, "stpnm", "stop"),
                    latitude=_as_float(row.get("lat"), "stop latitude", minimum=-90.0, maximum=90.0),
                    longitude=_as_float(
                        row.get("lon"), "stop longitude", minimum=-180.0, maximum=180.0
                    ),
                    detour_added=_as_string_tuple(row.get("dtradd")),
                    detour_removed=_as_string_tuple(row.get("dtrrem")),
                    ada=_as_bool(row.get("ada")) if row.get("ada") is not None else None,
                )
            )
        return tuple(stops)

    def get_stops(
        self, route: str, direction: str, now: datetime | None = None
    ) -> TrackerSnapshot[TrackerStop]:
        normalized_route = normalize_route_id(route)
        normalized_direction = normalize_direction(direction)
        current = _require_utc(now)
        cache_key = ("stops", normalized_route, normalized_direction)
        cached = self._cached(
            cache_key, self.settings.cta_tracker_reference_cache_ttl_seconds, current
        )
        if cached is not None:
            return cached

        root = self._request(
            "getstops",
            {"rt": normalized_route, "dir": normalized_direction},
            current,
        )
        try:
            stops = self._parse_stops(_list_field(root, "stops", "getstops"))
        except ValueError as exc:
            raise TrackerResponseError("CTA returned invalid stop data") from exc

        return self._store(
            cache_key, current, stops, None, self.settings.cta_tracker_vehicle_stale_seconds
        )

    def get_stops_by_ids(
        self, stop_ids: str | Sequence[str], now: datetime | None = None
    ) -> TrackerSnapshot[TrackerStop]:
        normalized = _normalize_ids_or_error(stop_ids, normalize_stop_id, "stop_id")
        current = _require_utc(now)
        cache_key = ("stops_by_ids", normalized)
        cached = self._cached(
            cache_key, self.settings.cta_tracker_reference_cache_ttl_seconds, current
        )
        if cached is not None:
            return cached

        root = self._request("getstops", {"stpid": ",".join(normalized)}, current)
        try:
            stops = self._parse_stops(_list_field(root, "stops", "getstops"))
        except ValueError as exc:
            raise TrackerResponseError("CTA returned invalid stop data") from exc

        return self._store(
            cache_key, current, stops, None, self.settings.cta_tracker_vehicle_stale_seconds
        )

    def get_vehicles(
        self, routes: str | Sequence[str], now: datetime | None = None
    ) -> TrackerSnapshot[TrackerVehicle]:
        normalized = _normalize_ids_or_error(routes, normalize_route_id, "route")
        current = _require_utc(now)
        cache_key = ("vehicles", normalized)
        cached = self._cached(
            cache_key, self.settings.cta_tracker_realtime_cache_ttl_seconds, current
        )
        if cached is not None:
            return cached

        root = self._request(
            "getvehicles",
            {"rt": ",".join(normalized), "tmres": "s"},
            current,
        )
        threshold = self.settings.cta_tracker_vehicle_stale_seconds
        try:
            vehicles: list[TrackerVehicle] = []
            seen: set[str] = set()
            for row in _list_field(root, "vehicle", "getvehicles"):
                if not isinstance(row, Mapping):
                    raise ValueError("vehicle must be an object")
                vehicle_id = _require_text(row, "vid", "vehicle")
                if vehicle_id in seen:
                    raise ValueError("duplicate vehicle identifier")
                seen.add(vehicle_id)
                route = _require_text(row, "rt", "vehicle")
                if route not in normalized:
                    raise ValueError("vehicle route does not match the request")
                raw_timestamp = _optional_text(row, "tmstmp")
                source_timestamp = (
                    parse_ct_timestamp(raw_timestamp) if raw_timestamp is not None else None
                )
                status, age = _age_status(source_timestamp, current, threshold)
                vehicles.append(
                    TrackerVehicle(
                        vehicle_id=vehicle_id,
                        route=route,
                        destination=_optional_text(row, "des") or "",
                        latitude=_as_float(row.get("lat"), "vehicle latitude", minimum=-90.0, maximum=90.0),
                        longitude=_as_float(
                            row.get("lon"), "vehicle longitude", minimum=-180.0, maximum=180.0
                        ),
                        heading=(
                            _as_int(row["hdg"], "vehicle heading", minimum=0, maximum=359)
                            if row.get("hdg") is not None
                            else None
                        ),
                        pattern_id=(
                            _as_int(row["pid"], "vehicle pattern id", minimum=0, maximum=10**9)
                            if row.get("pid") is not None
                            else None
                        ),
                        source_timestamp=source_timestamp,
                        location_status=status,
                        location_age_seconds=age,
                        is_live=status == "fresh",
                        delayed=_as_bool(row.get("dly")),
                        speed_mph=(
                            _as_int(row["spd"], "vehicle speed", minimum=0, maximum=200)
                            if row.get("spd") is not None
                            else None
                        ),
                        passenger_load=_optional_text(row, "psgld"),
                        zone=_optional_text(row, "zone"),
                    )
                )
        except ValueError as exc:
            raise TrackerResponseError("CTA returned invalid vehicle data") from exc

        source_timestamp = max(
            (
                vehicle.source_timestamp
                for vehicle in vehicles
                if vehicle.source_timestamp is not None
            ),
            default=None,
        )
        vehicle_status, vehicle_age = _aggregate_freshness(
            [vehicle.location_status for vehicle in vehicles],
            [vehicle.location_age_seconds for vehicle in vehicles],
        )
        return self._store(
            cache_key,
            current,
            tuple(vehicles),
            source_timestamp,
            threshold,
            freshness_status=vehicle_status,
            freshness_age_seconds=vehicle_age,
        )

    def get_predictions(
        self,
        stop_ids: str | Sequence[str],
        routes: str | Sequence[str] | None = None,
        top: int | None = None,
        now: datetime | None = None,
    ) -> TrackerSnapshot[TrackerPrediction]:
        normalized_stops = _normalize_ids_or_error(stop_ids, normalize_stop_id, "stop_id")
        normalized_routes = _normalize_ids_or_error(routes, normalize_route_id, "route")
        if top is not None and not 1 <= top <= MAX_PREDICTION_TOP:
            raise TrackerValidationError(
                f"top must be between 1 and {MAX_PREDICTION_TOP}"
            )

        current = _require_utc(now)
        cache_key = ("predictions", normalized_stops, normalized_routes, top)
        cached = self._cached(
            cache_key, self.settings.cta_tracker_realtime_cache_ttl_seconds, current
        )
        if cached is not None:
            return cached

        params: dict[str, str] = {"stpid": ",".join(normalized_stops), "tmres": "s"}
        if normalized_routes:
            params["rt"] = ",".join(normalized_routes)
        if top is not None:
            params["top"] = str(top)

        root = self._request("getpredictions", params, current)
        threshold = self.settings.cta_tracker_prediction_stale_seconds
        try:
            predictions: list[TrackerPrediction] = []
            for row in _list_field(root, "prd", "getpredictions"):
                if not isinstance(row, Mapping):
                    raise ValueError("prediction must be an object")
                prediction_type = _require_text(row, "typ", "prediction").upper()
                if prediction_type not in {"A", "D"}:
                    raise ValueError("prediction type must be A or D")
                generated_timestamp = parse_ct_timestamp(
                    _require_text(row, "tmstmp", "prediction")
                )
                predicted_timestamp = parse_ct_timestamp(
                    _require_text(row, "prdtm", "prediction")
                )
                status, age = _age_status(generated_timestamp, current, threshold)
                dynamic_action = (
                    _as_int(row["dyn"], "dynamic action", minimum=0, maximum=100)
                    if row.get("dyn") is not None
                    else None
                )
                predictions.append(
                    TrackerPrediction(
                        stop_id=_require_text(row, "stpid", "prediction"),
                        stop_name=_optional_text(row, "stpnm") or "",
                        vehicle_id=_require_text(row, "vid", "prediction"),
                        route=_require_text(row, "rt", "prediction"),
                        direction=_optional_text(row, "rtdir") or "",
                        destination=_optional_text(row, "des") or "",
                        prediction_type=prediction_type,
                        predicted_timestamp=predicted_timestamp,
                        generated_timestamp=generated_timestamp,
                        minutes=_prediction_minutes(row.get("prdctdn")),
                        delayed=_as_bool(row.get("dly")),
                        dynamic_action=dynamic_action,
                        is_canceled=dynamic_action in {17, 18},
                        status=status,
                        age_seconds=age or 0,
                        passenger_load=_optional_text(row, "psgld"),
                    )
                )
        except ValueError as exc:
            raise TrackerResponseError("CTA returned invalid prediction data") from exc

        source_timestamp = max(
            (prediction.generated_timestamp for prediction in predictions), default=None
        )
        prediction_status, prediction_age = _aggregate_freshness(
            [prediction.status for prediction in predictions],
            [prediction.age_seconds for prediction in predictions],
        )
        return self._store(
            cache_key,
            current,
            tuple(predictions),
            source_timestamp,
            threshold,
            freshness_status=prediction_status,
            freshness_age_seconds=prediction_age,
        )

    def close(self) -> None:
        """Close an owned HTTP client. Injected clients remain caller-owned."""
        if self._owns_client:
            close = getattr(self._client, "close", None)
            if callable(close):
                close()


_SERVICE_CACHE: dict[Settings, CtaBusTrackerService] = {}
_SERVICE_LOCK = threading.Lock()


def get_tracker_service(settings: Settings) -> CtaBusTrackerService:
    """Return a process-cached Bus Tracker connector for the given settings."""
    with _SERVICE_LOCK:
        service = _SERVICE_CACHE.get(settings)
        if service is None:
            service = CtaBusTrackerService(settings)
            _SERVICE_CACHE[settings] = service
        return service


def clear_tracker_service_cache() -> None:
    """Close and clear cached connectors. Intended for tests and reloads."""
    with _SERVICE_LOCK:
        for service in _SERVICE_CACHE.values():
            service.close()
        _SERVICE_CACHE.clear()
