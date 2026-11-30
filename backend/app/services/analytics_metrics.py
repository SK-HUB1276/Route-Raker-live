"""Pure aggregation functions for historical ridership analytics.

Every function operates on already-filtered real observations. No function
imputes missing values, invents observations, reads files, or calls services.
"""

from __future__ import annotations

import calendar
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Iterable, Literal, Sequence

from .analytics_common import DIRECTION_EPSILON, MetricLiteral
from .analytics_repository import AnalyticsDatasetSnapshot, RidershipObservation

SeriesGranularity = Literal["day", "week", "month"]
PeakGranularity = Literal["day_of_week", "week", "month", "weekday_weekend"]


def calendar_dates(start: date, end: date) -> tuple[date, ...]:
    """Return every inclusive calendar date in a window."""
    count = (end - start).days + 1
    if count <= 0:
        return ()
    return tuple(start + timedelta(days=index) for index in range(count))


def series_bucket_start(day: date, granularity: SeriesGranularity) -> date:
    """Return the inclusive start of a day/week/month series bucket."""
    if granularity == "day":
        return day
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    return date(day.year, day.month, 1)


def series_bucket_end(bucket: date, granularity: SeriesGranularity) -> date:
    """Return the inclusive end of a day/week/month series bucket."""
    if granularity == "day":
        return bucket
    if granularity == "week":
        return bucket + timedelta(days=6)
    last_day = calendar.monthrange(bucket.year, bucket.month)[1]
    return date(bucket.year, bucket.month, last_day)


def peak_bucket(
    day: date, granularity: PeakGranularity
) -> tuple[str, str]:
    """Return a stable bucket key and label for a supported peak period."""
    weekday = day.weekday()
    if granularity == "day_of_week":
        return str(weekday), calendar.day_name[weekday]
    if granularity == "weekday_weekend":
        label = "weekday" if weekday < 5 else "weekend"
        return label, label
    if granularity == "week":
        key = series_bucket_start(day, "week").isoformat()
        return key, f"week of {key}"
    key = series_bucket_start(day, "month").isoformat()
    return key, key[:7]


def route_summaries(
    records: Sequence[RidershipObservation],
    *,
    start: date,
    end: date,
) -> list[dict[str, object]]:
    """Compute total, average, and coverage for each observed route."""
    by_route: dict[str, list[RidershipObservation]] = defaultdict(list)
    for record in records:
        if not start <= record.date <= end:
            continue
        by_route[record.route].append(record)

    expected_days = (end - start).days + 1
    summaries: list[dict[str, object]] = []
    for route in sorted(by_route):
        rows = by_route[route]
        observed_dates = sorted({row.date for row in rows})
        total_rides = sum(row.rides for row in rows)
        summaries.append(
            {
                "route": route,
                "observed_days": len(observed_dates),
                "expected_days": max(expected_days, 0),
                "coverage_fraction": (
                    len(observed_dates) / expected_days if expected_days > 0 else 0.0
                ),
                "total_rides": total_rides,
                "avg_daily_rides": total_rides / len(observed_dates) if observed_dates else 0.0,
                "first_date": observed_dates[0] if observed_dates else None,
                "last_date": observed_dates[-1] if observed_dates else None,
            }
        )
    return summaries


def rank_routes(
    summaries: Sequence[dict[str, object]],
    *,
    metric: MetricLiteral,
    direction: Literal["asc", "desc"],
    limit: int,
    min_observation_days: int,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Rank routes deterministically and report low-observation exclusions."""
    included: list[dict[str, object]] = []
    excluded: list[dict[str, object]] = []
    for summary in summaries:
        observed_days = int(summary["observed_days"])
        if observed_days < min_observation_days:
            excluded.append(
                {
                    "route": summary["route"],
                    "reason": "insufficient_observations",
                    "observed_days": observed_days,
                }
            )
            continue
        included.append(summary)

    ordered = sorted(included, key=lambda item: str(item["route"]))
    ordered = sorted(
        ordered,
        key=lambda item: float(item[metric]),
        reverse=direction == "desc",
    )
    ranked = [
        {
            "rank": index,
            "route": item["route"],
            "value": float(item[metric]),
            "observed_days": item["observed_days"],
            "coverage_fraction": item["coverage_fraction"],
        }
        for index, item in enumerate(ordered[:limit], start=1)
    ]
    return ranked, excluded


def route_extremes(
    summaries: Sequence[dict[str, object]],
    *,
    metric: MetricLiteral,
    limit: int,
    min_observation_days: int,
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    """Return highest and lowest routes plus shared exclusions."""
    highest, _ = rank_routes(
        summaries,
        metric=metric,
        direction="desc",
        limit=limit,
        min_observation_days=min_observation_days,
    )
    lowest, excluded = rank_routes(
        summaries,
        metric=metric,
        direction="asc",
        limit=limit,
        min_observation_days=min_observation_days,
    )
    return highest, lowest, excluded


def temporal_series(
    records: Sequence[RidershipObservation],
    *,
    start: date,
    end: date,
    granularity: SeriesGranularity,
    metric: MetricLiteral,
    routes: Sequence[str] = (),
) -> list[dict[str, object]]:
    """Build daily, weekly, or monthly points, optionally broken out by route."""
    route_filter = frozenset(routes)
    per_route = bool(route_filter)
    expected_by_bucket = Counter(
        series_bucket_start(day, granularity) for day in calendar_dates(start, end)
    )
    grouped: dict[tuple[date, str | None], list[RidershipObservation]] = defaultdict(list)
    for record in records:
        if not start <= record.date <= end:
            continue
        if route_filter and record.route not in route_filter:
            continue
        bucket = series_bucket_start(record.date, granularity)
        key = (bucket, record.route) if per_route else (bucket, None)
        grouped[key].append(record)

    series: list[dict[str, object]] = []
    for (bucket, route), rows in sorted(
        grouped.items(), key=lambda item: (item[0][0], item[0][1] or "")
    ):
        observed_dates = {row.date for row in rows}
        total_rides = sum(row.rides for row in rows)
        expected_days = expected_by_bucket.get(bucket, 0)
        series.append(
            {
                "period_start": bucket,
                "period_end": series_bucket_end(bucket, granularity),
                "route": route,
                "rides": total_rides / len(observed_dates) if metric == "avg_daily_rides" else total_rides,
                "total_rides": total_rides,
                "observed_days": len(observed_dates),
                "coverage_fraction": len(observed_dates) / expected_days if expected_days else 0.0,
            }
        )
    return series


def day_of_week_summary(
    records: Sequence[RidershipObservation],
    *,
    metric: MetricLiteral,
    routes: Sequence[str] = (),
) -> list[dict[str, object]]:
    """Aggregate observed ridership by route and calendar weekday."""
    route_filter = frozenset(routes)
    grouped: dict[tuple[str, int], list[RidershipObservation]] = defaultdict(list)
    for record in records:
        if route_filter and record.route not in route_filter:
            continue
        grouped[(record.route, record.date.weekday())].append(record)

    result: list[dict[str, object]] = []
    for (route, weekday), rows in sorted(grouped.items()):
        observed_dates = {row.date for row in rows}
        total_rides = sum(row.rides for row in rows)
        result.append(
            {
                "route": route,
                "day_of_week": weekday,
                "day_name": calendar.day_name[weekday],
                "observed_days": len(observed_dates),
                "total_rides": total_rides,
                "avg_daily_rides": total_rides / len(observed_dates) if observed_dates else 0.0,
                "value": (
                    total_rides / len(observed_dates)
                    if metric == "avg_daily_rides" and observed_dates
                    else total_rides
                ),
            }
        )
    return result


def peak_periods(
    records: Sequence[RidershipObservation],
    *,
    granularity: PeakGranularity,
    top: int,
    routes: Sequence[str] = (),
) -> list[dict[str, object]]:
    """Rank the highest supported demand buckets by observed daily average."""
    route_filter = frozenset(routes)
    rides_by_date: dict[date, int] = defaultdict(int)
    for record in records:
        if route_filter and record.route not in route_filter:
            continue
        rides_by_date[record.date] += record.rides

    totals: dict[str, int] = defaultdict(int)
    dates: dict[str, set[date]] = defaultdict(set)
    labels: dict[str, str] = {}
    for day, rides in rides_by_date.items():
        key, label = peak_bucket(day, granularity)
        totals[key] += rides
        dates[key].add(day)
        labels[key] = label

    rows: list[dict[str, object]] = []
    for key, total_rides in totals.items():
        observed_days = len(dates[key])
        rows.append(
            {
                "period": key,
                "label": labels[key],
                "avg_daily_rides": total_rides / observed_days if observed_days else 0.0,
                "observed_days": observed_days,
            }
        )
    rows.sort(key=lambda item: (-float(item["avg_daily_rides"]), str(item["period"])))
    for index, row in enumerate(rows[:top], start=1):
        row["rank"] = index
    return rows[:top]


def growth_records(
    current_summaries: Sequence[dict[str, object]],
    baseline_summaries: Sequence[dict[str, object]],
    *,
    metric: MetricLiteral,
    routes: Sequence[str],
) -> list[dict[str, object]]:
    """Compare two explicit windows without zero-filling missing routes."""
    current_by_route = {str(item["route"]): item for item in current_summaries}
    baseline_by_route = {str(item["route"]): item for item in baseline_summaries}
    route_names = tuple(routes) or tuple(
        sorted(set(current_by_route) | set(baseline_by_route))
    )

    result: list[dict[str, object]] = []
    for route in route_names:
        current = current_by_route.get(route)
        baseline = baseline_by_route.get(route)
        if current is None or baseline is None:
            if current is None and baseline is None:
                reason = "route_missing_in_both_windows"
            elif current is None:
                reason = "route_missing_in_current_window"
            else:
                reason = "route_missing_in_baseline_window"
            result.append(
                {
                    "route": route,
                    "baseline_value": None,
                    "current_value": None,
                    "change_abs": None,
                    "change_pct": None,
                    "direction": "unavailable",
                    "reason": reason,
                }
            )
            continue

        baseline_value = float(baseline[metric])
        current_value = float(current[metric])
        change_abs = current_value - baseline_value
        if abs(baseline_value) <= DIRECTION_EPSILON:
            change_pct = None
        else:
            change_pct = change_abs / baseline_value
        if change_abs > DIRECTION_EPSILON:
            direction = "growth"
        elif change_abs < -DIRECTION_EPSILON:
            direction = "decline"
        else:
            direction = "flat"
        result.append(
            {
                "route": route,
                "baseline_value": baseline_value,
                "current_value": current_value,
                "change_abs": change_abs,
                "change_pct": change_pct,
                "direction": direction,
                "reason": "zero_baseline" if change_pct is None else None,
            }
        )
    return result


def network_summary(
    records: Sequence[RidershipObservation],
) -> dict[str, object]:
    """Summarize network ridership over the selected window."""
    observed_dates = {record.date for record in records}
    route_count = len({record.route for record in records})
    total_rides = sum(record.rides for record in records)
    return {
        "network_total_rides": total_rides,
        "avg_daily_network_rides": total_rides / len(observed_dates) if observed_dates else 0.0,
        "observed_days": len(observed_dates),
        "route_count": route_count,
        "latest_date": max(observed_dates) if observed_dates else None,
    }


def _distribution(values: Sequence[int], *, bin_count: int = 5) -> list[dict[str, object]]:
    """Build equal-width bins from actual route totals."""
    if not values:
        return []
    minimum = min(values)
    maximum = max(values)
    if minimum == maximum:
        return [
            {
                "bin_start": float(minimum),
                "bin_end": float(maximum),
                "route_count": len(values),
            }
        ]
    width = (maximum - minimum) / bin_count
    buckets: list[dict[str, object]] = []
    for index in range(bin_count):
        low = minimum + index * width
        high = minimum + (index + 1) * width
        count = sum(
            1
            for value in values
            if (low <= value < high) or (index == bin_count - 1 and value == maximum)
        )
        buckets.append(
            {"bin_start": low, "bin_end": high, "route_count": count}
        )
    return buckets


def network_contribution(
    records: Sequence[RidershipObservation],
    *,
    limit: int,
) -> tuple[int, list[dict[str, object]], list[dict[str, object]]]:
    """Compute route shares of network ridership and a distribution profile."""
    network_total_rides = sum(record.rides for record in records)
    totals: dict[str, int] = defaultdict(int)
    for record in records:
        totals[record.route] += record.rides

    contributions: list[dict[str, object]] = []
    for route, total_rides in sorted(
        totals.items(), key=lambda item: (-item[1], item[0])
    )[:limit]:
        contributions.append(
            {
                "route": route,
                "total_rides": total_rides,
                "share_pct": (
                    100.0 * total_rides / network_total_rides if network_total_rides > 0 else 0.0
                ),
            }
        )
    return network_total_rides, contributions, _distribution(list(totals.values()))


def quality_report(
    records: Sequence[RidershipObservation],
    *,
    snapshot: AnalyticsDatasetSnapshot,
    start: date,
    end: date,
    expected_routes: Iterable[str],
    sample_limit: int,
) -> dict[str, object]:
    """Compute missingness, duplicates, and coverage against an explicit policy."""
    days = calendar_dates(start, end)
    routes = tuple(sorted(set(expected_routes)))
    expected_keys = {(route, day) for route in routes for day in days}
    observed_keys = {(record.route, record.date) for record in records}
    observed_expected = observed_keys & expected_keys
    missing_keys = expected_keys - observed_expected

    observed_by_route: dict[str, set[date]] = defaultdict(set)
    for record in records:
        observed_by_route[record.route].add(record.date)

    missing_dates_all = [day for day in days if not any(record.date == day for record in records)]
    missing_routes_all = [route for route in routes if not observed_by_route.get(route)]
    duplicate_keys_all = [
        key for key in snapshot.duplicate_keys if start <= key[1] <= end
    ]

    coverage_by_route = []
    for route in routes:
        observed_days = len(observed_by_route.get(route, set()))
        coverage_by_route.append(
            {
                "route": route,
                "expected_days": len(days),
                "observed_days": observed_days,
                "coverage_fraction": observed_days / len(days) if days else 0.0,
            }
        )

    summary = {
        "expected_route_days": len(expected_keys),
        "observed_route_days": len(observed_expected),
        "missing_route_day_count": len(missing_keys),
        "coverage_fraction": (
            len(observed_expected) / len(expected_keys) if expected_keys else 0.0
        ),
        "missing_date_count": len(missing_dates_all),
        "missing_date_count_truncated": len(missing_dates_all) > sample_limit,
        "missing_route_count": len(missing_routes_all),
        "missing_route_count_truncated": len(missing_routes_all) > sample_limit,
        "duplicate_key_count": len(duplicate_keys_all),
        "duplicate_key_count_truncated": len(duplicate_keys_all) > sample_limit,
        "zero_ride_count": sum(1 for record in records if record.rides == 0),
        "invalid_row_count": snapshot.invalid_row_count,
    }
    return {
        "summary": summary,
        "missing_dates": missing_dates_all[:sample_limit],
        "missing_routes": missing_routes_all[:sample_limit],
        "duplicate_keys": [
            {"route": route, "date": day}
            for route, day in duplicate_keys_all[:sample_limit]
        ],
        "coverage_by_route": coverage_by_route,
        "source_hash": snapshot.source_hash,
    }
