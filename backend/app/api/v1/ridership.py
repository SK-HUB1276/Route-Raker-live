"""Endpoint for the latest live daily CTA bus ridership snapshot."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException

from ...core.config import Settings, get_settings
from ...schemas.ridership import (
    RidershipFreshnessResponse,
    RidershipLatestResponse,
    RidershipRecordResponse,
)
from ...services.cta_socrata import (
    CtaSocrataService,
    SocrataAPIError,
    SocrataConfigurationError,
    SocrataTimeoutError,
    SocrataValidationError,
    get_socrata_service,
    parse_timestamp,
)

logger = logging.getLogger(__name__)
CHICAGO_TZ = ZoneInfo("America/Chicago")

router = APIRouter(tags=["ridership"])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_ridership_service(settings: Settings = Depends(get_settings)) -> CtaSocrataService:
    """Return the process-cached server-side Socrata connector."""
    try:
        return get_socrata_service(settings)
    except SocrataConfigurationError as exc:
        logger.exception("Ridership connector configuration is invalid")
        raise HTTPException(
            status_code=503, detail="Ridership service is unavailable"
        ) from exc


def _build_freshness(
    snapshot, settings: Settings, now
) -> RidershipFreshnessResponse:
    as_of = parse_timestamp(now).astimezone(CHICAGO_TZ).date()
    source_updated_at = snapshot.source_updated_at

    if snapshot.latest_service_date is None:
        return RidershipFreshnessResponse(
            status="unknown",
            age_days=None,
            threshold_days=settings.ridership_freshness_days,
            as_of=as_of,
            source_updated_at=source_updated_at,
        )

    age_days = (as_of - snapshot.latest_service_date).days
    if age_days < 0:
        status = "unknown"
    elif age_days <= settings.ridership_freshness_days:
        status = "fresh"
    else:
        status = "stale"

    return RidershipFreshnessResponse(
        status=status,
        age_days=age_days,
        threshold_days=settings.ridership_freshness_days,
        as_of=as_of,
        source_updated_at=source_updated_at,
    )


@router.get(
    "/ridership/latest",
    response_model=RidershipLatestResponse,
    summary="Latest daily CTA bus ridership",
)
def latest_ridership(
    service: CtaSocrataService = Depends(get_ridership_service),
    settings: Settings = Depends(get_settings),
) -> RidershipLatestResponse:
    """Return the actual latest daily ridership records, never model forecasts."""
    now = _utc_now()
    try:
        snapshot = service.get_latest(now)
    except SocrataTimeoutError as exc:
        logger.warning("Ridership source timed out: %s", exc)
        raise HTTPException(
            status_code=504, detail="Ridership source request timed out"
        ) from exc
    except SocrataValidationError as exc:
        logger.warning("Ridership source returned invalid data: %s", exc)
        raise HTTPException(
            status_code=502, detail="Ridership source returned invalid data"
        ) from exc
    except (SocrataAPIError, SocrataConfigurationError) as exc:
        logger.warning("Ridership source request failed: %s", exc)
        raise HTTPException(
            status_code=502, detail="Ridership source request failed"
        ) from exc

    records = [
        RidershipRecordResponse(
            route=record.route,
            date=record.date,
            daytype=record.daytype,
            rides=record.rides,
        )
        for record in snapshot.records
    ]

    return RidershipLatestResponse(
        source=snapshot.source,
        status=snapshot.status,
        fetched_at=snapshot.fetched_at,
        latest_service_date=snapshot.latest_service_date,
        records=records,
        record_count=len(records),
        freshness=_build_freshness(snapshot, settings, now),
    )
