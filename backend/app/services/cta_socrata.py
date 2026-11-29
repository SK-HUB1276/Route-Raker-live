"""Server-side Socrata connector for the latest daily CTA bus ridership.

This service is deliberately separate from the frozen CTA CSV and from the
forecast feature/history services. It reads only the approved public Socrata
resource, validates every row, and stores an optional operational cache inside
the RouteRanker application tree.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Mapping

import httpx

from ..core.config import (
    DEFAULT_SOCRATA_DATASET_ID,
    DEFAULT_SOCRATA_RESOURCE_URL,
    Settings,
)
from .history import normalize_route

logger = logging.getLogger(__name__)

CACHE_VERSION = 1
LATEST_SELECT = "max(date) as latest_date"
RECORD_SELECT = "route,date,daytype,rides,:updated_at as source_updated_at"
REQUIRED_FIELDS = ("route", "date", "daytype", "rides")
VALID_DAYTYPES = ("W", "A", "U")
VALID_DAYTYPE_SET = frozenset(VALID_DAYTYPES)
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_DATE_LITERAL_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?$"
)


class SocrataError(RuntimeError):
    """Base class for external ridership connector failures."""


class SocrataConfigurationError(SocrataError):
    """Raised when ridership connector settings violate required boundaries."""


class SocrataTimeoutError(SocrataError):
    """Raised when the Socrata resource does not respond within the timeout."""


class SocrataAPIError(SocrataError):
    """Raised when Socrata cannot be reached or returns an unusable response."""


class SocrataValidationError(SocrataError):
    """Raised when Socrata returns missing, invalid, or duplicate records."""


@dataclass(frozen=True)
class RidershipRecord:
    """One validated route-wise daily ridership observation."""

    route: str
    date: date
    daytype: str
    rides: float


@dataclass(frozen=True)
class RidershipSnapshot:
    """A complete, validated snapshot of the latest service date."""

    source: str
    status: Literal["ok", "empty"]
    fetched_at: datetime
    latest_service_date: date | None
    records: tuple[RidershipRecord, ...]
    source_updated_at: datetime | None


def _iso_timestamp_text(raw: str) -> str:
    text = raw.strip()
    if text.endswith("Z"):
        return text[:-1] + "+00:00"
    return text


def parse_service_date(raw: Any) -> date:
    """Parse a Socrata date value into a calendar date without timezone shifts."""
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if not isinstance(raw, str):
        raise ValueError("date must be a string")
    text = raw.strip()
    if not text:
        raise ValueError("date must not be empty")
    if "T" in text or " " in text:
        return datetime.fromisoformat(_iso_timestamp_text(text)).date()
    return date.fromisoformat(text)


def parse_timestamp(raw: Any) -> datetime:
    """Parse an ISO timestamp and normalize it to UTC."""
    if isinstance(raw, datetime):
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise ValueError("timestamp must not be empty")
        value = datetime.fromisoformat(_iso_timestamp_text(text))
    else:
        raise ValueError("timestamp must be a string")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def format_timestamp(value: datetime) -> str:
    """Serialize a UTC timestamp in the format used by the Socrata resource."""
    return parse_timestamp(value).isoformat().replace("+00:00", "Z")


def parse_daytype(raw: Any) -> str:
    """Validate and normalize the CTA day type to W, A, or U."""
    if not isinstance(raw, str):
        raise ValueError("daytype must be a string")
    value = raw.strip().upper()
    if value not in VALID_DAYTYPE_SET:
        raise ValueError(f"daytype must be one of {', '.join(VALID_DAYTYPES)}")
    return value


def parse_rides(raw: Any) -> float:
    """Validate ridership as a finite, nonnegative numeric value."""
    if isinstance(raw, bool):
        raise ValueError("rides must be numeric")
    try:
        if isinstance(raw, str):
            text = raw.strip().replace(",", "")
            if not text:
                raise ValueError
            value = Decimal(text)
        elif isinstance(raw, (int, float, Decimal)):
            value = Decimal(str(raw))
        else:
            raise ValueError
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("rides must be numeric") from exc
    if not value.is_finite():
        raise ValueError("rides must be finite")
    if value < 0:
        raise ValueError("rides must be non-negative")
    return float(value)


def parse_record(row: Any) -> tuple[RidershipRecord, datetime | None]:
    """Validate one source row and return its optional source update timestamp."""
    if not isinstance(row, Mapping):
        raise ValueError("record must be an object")

    missing = []
    for field in REQUIRED_FIELDS:
        raw = row.get(field)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            missing.append(field)
    if missing:
        raise ValueError(f"missing required field(s): {', '.join(missing)}")

    if not isinstance(row["route"], str):
        raise ValueError("route must be a string")
    route = normalize_route(row["route"])
    observation_date = parse_service_date(row["date"])
    daytype = parse_daytype(row["daytype"])
    rides = parse_rides(row["rides"])

    source_updated_at: datetime | None = None
    raw_updated = row.get("source_updated_at")
    if raw_updated is not None and not (
        isinstance(raw_updated, str) and not raw_updated.strip()
    ):
        source_updated_at = parse_timestamp(raw_updated)

    return (
        RidershipRecord(
            route=route,
            date=observation_date,
            daytype=daytype,
            rides=rides,
        ),
        source_updated_at,
    )


def parse_records(
    payload: Any, *, start: int = 1
) -> tuple[tuple[RidershipRecord, ...], datetime | None]:
    """Validate a full page, rejecting any missing, invalid, or duplicate row."""
    if not isinstance(payload, list):
        raise SocrataValidationError("Socrata record payload must be a JSON array")

    records: list[RidershipRecord] = []
    source_updates: list[datetime] = []
    seen: set[tuple[str, date]] = set()
    issues: list[str] = []

    for index, row in enumerate(payload, start=start):
        try:
            record, source_updated_at = parse_record(row)
        except ValueError as exc:
            issues.append(f"row {index}: {exc}")
            continue

        key = (record.route, record.date)
        if key in seen:
            issues.append(
                f"row {index}: duplicate route/date key "
                f"{record.route}/{record.date.isoformat()}"
            )
            continue
        seen.add(key)
        records.append(record)
        if source_updated_at is not None:
            source_updates.append(source_updated_at)

    if issues:
        raise SocrataValidationError(
            "invalid ridership payload: " + "; ".join(issues)
        )

    return tuple(records), max(source_updates, default=None)


def calculate_latest_service_date(
    records: Any,
) -> date | None:
    """Return the actual maximum service date among validated records."""
    dates = [record.date for record in records]
    return max(dates) if dates else None


def _assert_latest_date(
    records: tuple[RidershipRecord, ...], expected: date
) -> None:
    actual = calculate_latest_service_date(records)
    if not records or actual != expected:
        raise SocrataValidationError(
            "latest service date does not match the maximum returned record date"
        )


def _parse_latest_date_payload(payload: Any) -> tuple[date | None, str | None]:
    if not isinstance(payload, list):
        raise SocrataValidationError("Socrata latest-date payload must be a JSON array")
    if not payload:
        return None, None
    if len(payload) != 1 or not isinstance(payload[0], Mapping):
        raise SocrataValidationError("Socrata latest-date payload must contain one object")

    row = payload[0]
    if "latest_date" not in row:
        raise SocrataValidationError("Socrata latest-date payload is missing latest_date")
    raw = row["latest_date"]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, None

    raw_text = str(raw).strip()
    if not _DATE_LITERAL_RE.fullmatch(raw_text):
        raise SocrataValidationError("Socrata returned an unrecognized latest date")
    return parse_service_date(raw_text), raw_text


class CtaSocrataService:
    """Retrieve, validate, and cache the latest daily CTA bus ridership."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self._validate_settings()
        if client is None:
            client = httpx.Client(timeout=httpx.Timeout(settings.socrata_timeout_seconds))
        self._client = client
        self._owns_client = client is None
        self._lock = threading.RLock()
        self._snapshot: RidershipSnapshot | None = None

    @property
    def source(self) -> str:
        return f"socrata:{self.settings.socrata_dataset_id}"

    def _validate_settings(self) -> None:
        if self.settings.socrata_resource_url != DEFAULT_SOCRATA_RESOURCE_URL:
            raise SocrataConfigurationError(
                "only the approved CTA daily ridership resource is allowed"
            )
        if self.settings.socrata_dataset_id != DEFAULT_SOCRATA_DATASET_ID:
            raise SocrataConfigurationError(
                "only the approved CTA daily ridership dataset is allowed"
            )

        project_root = self.settings.app_dir.parent.parent.resolve()
        cache_path = self.settings.ridership_cache_path.expanduser().resolve()
        if not cache_path.is_relative_to(project_root):
            raise SocrataConfigurationError(
                "ridership cache path must stay inside the RouteRanker application tree"
            )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": "RouteRanker-App/1.0",
        }
        if self.settings.socrata_app_token:
            headers["X-App-Token"] = self.settings.socrata_app_token
        return headers

    def _request_json(self, params: dict[str, str]) -> list[Any]:
        last_error: SocrataError | None = None
        attempts = self.settings.socrata_retries + 1

        for attempt in range(attempts):
            try:
                response = self._client.get(
                    self.settings.socrata_resource_url,
                    params=params,
                    headers=self._headers(),
                    timeout=self.settings.socrata_timeout_seconds,
                )
                response.raise_for_status()
                payload = response.json()
            except httpx.TimeoutException as exc:
                last_error = SocrataTimeoutError("Socrata request timed out")
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                error = SocrataAPIError(f"Socrata returned HTTP {status}")
                if status not in RETRYABLE_STATUS_CODES:
                    raise error from exc
                last_error = error
            except httpx.TransportError as exc:
                last_error = SocrataAPIError("Socrata network request failed")
            except ValueError as exc:
                raise SocrataAPIError("Socrata returned invalid JSON") from exc
            else:
                if not isinstance(payload, list):
                    raise SocrataAPIError("Socrata response must be a JSON array")
                return payload

            if attempt + 1 < attempts:
                time.sleep(
                    self.settings.socrata_retry_backoff_seconds * (2**attempt)
                )

        assert last_error is not None
        raise last_error

    def _fetch_from_source(self, now: datetime) -> RidershipSnapshot:
        latest_payload = self._request_json(
            {"$select": LATEST_SELECT, "$limit": "1"}
        )
        latest_date, latest_raw = _parse_latest_date_payload(latest_payload)

        if latest_date is None or latest_raw is None:
            return RidershipSnapshot(
                source=self.source,
                status="empty",
                fetched_at=parse_timestamp(now),
                latest_service_date=None,
                records=(),
                source_updated_at=None,
            )

        page_size = self.settings.socrata_page_size
        all_records: list[RidershipRecord] = []
        source_updates: list[datetime] = []

        for page_number in range(self.settings.socrata_max_pages):
            offset = page_number * page_size
            payload = self._request_json(
                {
                    "$select": RECORD_SELECT,
                    "$where": f"date='{latest_raw}'",
                    "$order": "route ASC, date ASC",
                    "$limit": str(page_size),
                    "$offset": str(offset),
                }
            )
            records, source_updated_at = parse_records(payload, start=offset + 1)
            all_records.extend(records)
            if source_updated_at is not None:
                source_updates.append(source_updated_at)

            if len(payload) < page_size:
                break
        else:
            raise SocrataAPIError(
                "ridership pagination exceeded the configured page limit"
            )

        records_tuple = tuple(all_records)
        _assert_latest_date(records_tuple, latest_date)

        return RidershipSnapshot(
            source=self.source,
            status="ok",
            fetched_at=parse_timestamp(now),
            latest_service_date=latest_date,
            records=records_tuple,
            source_updated_at=max(source_updates, default=None),
        )

    def _cache_path(self) -> Path:
        return self.settings.ridership_cache_path.expanduser().resolve()

    def _cache_is_fresh(self, snapshot: RidershipSnapshot, now: datetime) -> bool:
        age_seconds = (now - snapshot.fetched_at).total_seconds()
        return age_seconds <= self.settings.ridership_cache_ttl_seconds

    def _parse_cache_payload(self, payload: Any) -> RidershipSnapshot:
        if not isinstance(payload, Mapping):
            raise ValueError("cache payload must be an object")
        if payload.get("version") != CACHE_VERSION:
            raise ValueError("unsupported cache version")
        if payload.get("source") != self.source:
            raise ValueError("cache source does not match the configured source")

        raw_fetched_at = payload.get("fetched_at")
        if raw_fetched_at is None:
            raise ValueError("cache is missing fetched_at")
        fetched_at = parse_timestamp(raw_fetched_at)

        raw_records = payload.get("records")
        if not isinstance(raw_records, list):
            raise ValueError("cache records must be an array")
        records, _ = parse_records(raw_records, start=1)

        raw_latest = payload.get("latest_service_date")
        if raw_latest is None or (
            isinstance(raw_latest, str) and not raw_latest.strip()
        ):
            latest_service_date = None
        else:
            latest_service_date = parse_service_date(raw_latest)

        expected_status = "empty" if latest_service_date is None else "ok"
        if payload.get("status") != expected_status:
            raise ValueError("cache status does not match its records")

        if latest_service_date is None:
            if records:
                raise ValueError("empty cache must not contain records")
        else:
            _assert_latest_date(records, latest_service_date)

        raw_source_updated = payload.get("source_updated_at")
        source_updated_at = (
            parse_timestamp(raw_source_updated)
            if raw_source_updated is not None
            else None
        )

        return RidershipSnapshot(
            source=self.source,
            status=expected_status,
            fetched_at=fetched_at,
            latest_service_date=latest_service_date,
            records=records,
            source_updated_at=source_updated_at,
        )

    def _load_cache(self, now: datetime) -> RidershipSnapshot | None:
        path = self._cache_path()
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            snapshot = self._parse_cache_payload(payload)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, SocrataValidationError) as exc:
            logger.warning("Ignoring invalid ridership cache: %s", exc)
            return None

        if not self._cache_is_fresh(snapshot, now):
            return None
        return snapshot

    def _write_cache(self, snapshot: RidershipSnapshot) -> None:
        path = self._cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": CACHE_VERSION,
            "source": snapshot.source,
            "status": snapshot.status,
            "fetched_at": format_timestamp(snapshot.fetched_at),
            "latest_service_date": (
                snapshot.latest_service_date.isoformat()
                if snapshot.latest_service_date is not None
                else None
            ),
            "source_updated_at": (
                format_timestamp(snapshot.source_updated_at)
                if snapshot.source_updated_at is not None
                else None
            ),
            "records": [
                {
                    "route": record.route,
                    "date": record.date.isoformat(),
                    "daytype": record.daytype,
                    "rides": record.rides,
                }
                for record in snapshot.records
            ],
        }

        handle, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise

    def get_latest(self, now: datetime | None = None) -> RidershipSnapshot:
        """Return a validated snapshot, using in-memory or disk cache when fresh."""
        current_time = parse_timestamp(now) if now is not None else datetime.now(timezone.utc)

        with self._lock:
            if self._snapshot is not None and self._cache_is_fresh(
                self._snapshot, current_time
            ):
                return self._snapshot

            cached = self._load_cache(current_time)
            if cached is not None:
                self._snapshot = cached
                return cached

            snapshot = self._fetch_from_source(current_time)
            try:
                self._write_cache(snapshot)
            except OSError as exc:
                logger.warning("Could not write ridership cache: %s", exc)
            self._snapshot = snapshot
            return snapshot

    def close(self) -> None:
        """Close an owned HTTP client. Injected clients remain caller-owned."""
        if self._owns_client:
            close = getattr(self._client, "close", None)
            if callable(close):
                close()


_SERVICE_CACHE: dict[Settings, CtaSocrataService] = {}
_SERVICE_LOCK = threading.Lock()


def get_socrata_service(settings: Settings) -> CtaSocrataService:
    """Return a process-cached ridership connector for the given settings."""
    with _SERVICE_LOCK:
        service = _SERVICE_CACHE.get(settings)
        if service is None:
            service = CtaSocrataService(settings)
            _SERVICE_CACHE[settings] = service
        return service


def clear_socrata_service_cache() -> None:
    """Close and clear cached connectors. Intended for tests and reloads."""
    with _SERVICE_LOCK:
        for service in _SERVICE_CACHE.values():
            service.close()
        _SERVICE_CACHE.clear()
