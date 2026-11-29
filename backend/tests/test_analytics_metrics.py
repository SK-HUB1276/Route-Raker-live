"""Pure aggregation tests for historical ridership analytics."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.services.analytics_common import AnalyticsDataset
from app.services.analytics_metrics import (
    day_of_week_summary,
    growth_records,
    network_contribution,
    network_summary,
    peak_periods,
    quality_report,
    rank_routes,
    route_summaries,
    temporal_series,
)
from app.services.analytics_repository import CtaAnalyticsRepository

from analytics_fixtures import build_analytics_settings

START = date(2024, 8, 1)
END = date(2024, 8, 14)


@pytest.fixture()
def observations(tmp_path: Path):
    settings = build_analytics_settings(tmp_path)
    return CtaAnalyticsRepository(settings).load(AnalyticsDataset.FROZEN_RAW).observations


def test_route_totals_and_averages_use_observed_days(observations) -> None:
    summaries = route_summaries(observations, start=START, end=END)
    by_route = {str(item["route"]): item for item in summaries}

    assert list(by_route) == ["1", "79", "X9"]
    assert by_route["1"]["total_rides"] == 9_739
    assert by_route["1"]["observed_days"] == 10
    assert by_route["1"]["expected_days"] == 14
    assert by_route["1"]["avg_daily_rides"] == pytest.approx(973.9)
    assert by_route["1"]["coverage_fraction"] == pytest.approx(10 / 14)

    assert by_route["79"]["total_rides"] == 193_846
    assert by_route["79"]["observed_days"] == 14
    assert by_route["79"]["avg_daily_rides"] == pytest.approx(193_846 / 14)

    assert by_route["X9"]["total_rides"] == 47_056
    assert by_route["X9"]["avg_daily_rides"] == pytest.approx(4_705.6)


def test_ranking_is_deterministic_and_ties_break_by_route(observations) -> None:
    summaries = route_summaries(observations, start=START, end=END)

    ranked, excluded = rank_routes(
        summaries,
        metric="avg_daily_rides",
        direction="desc",
        limit=10,
        min_observation_days=2,
    )
    repeated, _ = rank_routes(
        summaries,
        metric="avg_daily_rides",
        direction="desc",
        limit=10,
        min_observation_days=2,
    )

    assert [item["route"] for item in ranked] == ["79", "X9", "1"]
    assert ranked == repeated
    assert excluded == []

    # Two copies of one real route summary verify the route-string tie-break
    # without introducing invented passenger counts.
    tied = [{**summaries[0], "route": "X9"}, {**summaries[0], "route": "1"}]
    asc, _ = rank_routes(
        tied, metric="avg_daily_rides", direction="asc", limit=10, min_observation_days=1
    )
    desc, _ = rank_routes(
        tied, metric="avg_daily_rides", direction="desc", limit=10, min_observation_days=1
    )
    assert [item["route"] for item in asc] == ["1", "X9"]
    assert [item["route"] for item in desc] == ["1", "X9"]


def test_low_observation_routes_are_explicitly_excluded(observations) -> None:
    summaries = route_summaries(observations, start=START, end=END)

    ranked, excluded = rank_routes(
        summaries,
        metric="total_rides",
        direction="desc",
        limit=10,
        min_observation_days=11,
    )

    assert [item["route"] for item in ranked] == ["79"]
    assert {item["route"] for item in excluded} == {"1", "X9"}
    assert all(item["reason"] == "insufficient_observations" for item in excluded)


def test_weekly_and_monthly_buckets_use_calendar_definitions(observations) -> None:
    weekly = temporal_series(
        observations,
        start=START,
        end=END,
        granularity="week",
        metric="total_rides",
    )
    monthly = temporal_series(
        observations,
        start=START,
        end=END,
        granularity="month",
        metric="total_rides",
    )

    assert [(point["period_start"], point["period_end"]) for point in weekly] == [
        (date(2024, 7, 29), date(2024, 8, 4)),
        (date(2024, 8, 5), date(2024, 8, 11)),
        (date(2024, 8, 12), date(2024, 8, 18)),
    ]
    assert [point["total_rides"] for point in weekly] == [65_977, 123_933, 60_731]

    assert len(monthly) == 1
    assert monthly[0]["period_start"] == date(2024, 8, 1)
    assert monthly[0]["period_end"] == date(2024, 8, 31)
    assert monthly[0]["total_rides"] == 250_641


def test_daily_series_can_be_broken_out_by_route(observations) -> None:
    points = temporal_series(
        observations,
        start=START,
        end=date(2024, 8, 2),
        granularity="day",
        metric="total_rides",
        routes=("1", "79"),
    )

    assert [(point["period_start"], point["route"], point["total_rides"]) for point in points] == [
        (date(2024, 8, 1), "1", 990),
        (date(2024, 8, 1), "79", 15_493),
        (date(2024, 8, 2), "1", 627),
        (date(2024, 8, 2), "79", 15_326),
    ]


def test_day_of_week_uses_calendar_weekday(observations) -> None:
    rows = day_of_week_summary(observations, metric="avg_daily_rides")

    route79_sunday = next(
        item
        for item in rows
        if item["route"] == "79" and item["day_of_week"] == 6
    )
    assert route79_sunday["day_name"] == "Sunday"
    assert route79_sunday["observed_days"] == 2
    assert route79_sunday["total_rides"] == 20_721
    assert route79_sunday["avg_daily_rides"] == pytest.approx(10_360.5)


def test_peak_periods_rank_supported_daily_buckets(observations) -> None:
    peaks = peak_periods(
        observations,
        granularity="weekday_weekend",
        top=2,
    )

    assert [item["period"] for item in peaks] == ["weekday", "weekend"]
    assert peaks[0]["observed_days"] == 10
    assert peaks[0]["avg_daily_rides"] == pytest.approx(205_274 / 10)
    assert peaks[1]["observed_days"] == 4
    assert peaks[1]["avg_daily_rides"] == pytest.approx(45_367 / 4)


def test_growth_handles_zero_baseline_and_missing_routes(observations) -> None:
    current = route_summaries(observations, start=date(2024, 8, 8), end=date(2024, 8, 14))
    baseline = route_summaries(observations, start=START, end=date(2024, 8, 7))

    growth = growth_records(
        current,
        baseline,
        metric="avg_daily_rides",
        routes=("1", "79", "999"),
    )
    by_route = {item["route"]: item for item in growth}

    assert by_route["79"]["direction"] == "decline"
    assert by_route["79"]["change_abs"] < 0
    assert by_route["1"]["direction"] == "decline"
    assert by_route["999"]["direction"] == "unavailable"
    assert by_route["999"]["reason"] == "route_missing_in_both_windows"

    zero_baseline = [{**baseline[0], "total_rides": 0, "avg_daily_rides": 0.0}]
    zero_growth = growth_records(
        current[:1], zero_baseline, metric="avg_daily_rides", routes=("1",)
    )
    assert zero_growth[0]["change_pct"] is None
    assert zero_growth[0]["reason"] == "zero_baseline"


def test_network_summary_and_contribution_share_one_denominator(observations) -> None:
    summary = network_summary(observations)
    total, contributions, distribution = network_contribution(observations, limit=10)

    assert summary["network_total_rides"] == 250_641
    assert summary["route_count"] == 3
    assert summary["observed_days"] == 14
    assert summary["avg_daily_network_rides"] == pytest.approx(250_641 / 14)
    assert total == summary["network_total_rides"]
    assert [item["route"] for item in contributions] == ["79", "X9", "1"]
    assert sum(float(item["share_pct"]) for item in contributions) == pytest.approx(100.0)
    assert sum(item["route_count"] for item in distribution) == 3


def test_quality_counts_missing_route_days_and_duplicates(tmp_path: Path) -> None:
    settings = build_analytics_settings(tmp_path)
    snapshot = CtaAnalyticsRepository(settings).load(AnalyticsDataset.FROZEN_RAW)
    records = tuple(
        record for record in snapshot.observations if START <= record.date <= END
    )

    payload = quality_report(
        records,
        snapshot=snapshot,
        start=START,
        end=END,
        expected_routes=("1", "79", "X9"),
        sample_limit=3,
    )
    summary = payload["summary"]

    assert summary["expected_route_days"] == 42
    assert summary["observed_route_days"] == 34
    assert summary["missing_route_day_count"] == 8
    assert summary["coverage_fraction"] == pytest.approx(34 / 42)
    assert summary["missing_date_count"] == 0
    assert summary["missing_route_count"] == 0
    assert summary["duplicate_key_count"] == 0
    assert summary["zero_ride_count"] == 0
    assert summary["invalid_row_count"] == 0
    assert payload["source_hash"] == snapshot.source_hash
