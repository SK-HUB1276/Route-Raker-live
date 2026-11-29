"""P2 historical feature generation tests using controlled temporary fixtures."""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services.contract import FeatureContract
from app.services.historical_features import NO_DONOR_REASON, UNSUPPORTED_ROUTE, HistoricalFeatureService

TARGET = date(2026, 7, 31)
ALL_LAGS = (1, 7, 14, 21, 28)
LAG_DATES = {lag: TARGET - timedelta(days=lag) for lag in ALL_LAGS}
EXPECTED_LAGS = {1: 1101, 7: 1107, 14: 1114, 21: 1121, 28: 1128}
KNOWN_ROUTES = ("1", "2")
EXPECTED_NAMES = (
    "route",
    "day_of_week",
    "month",
    "is_weekend",
    "lag_1d_boardings",
    "lag_7d_boardings",
    "lag_14d_boardings",
    "lag_21d_boardings",
    "lag_28d_boardings",
    "seasonal_lag_observations",
    "past_four_same_weekdays_mean",
    "lag_28_available",
)
LAG_KEYS = {1: "lag_1d_boardings", 7: "lag_7d_boardings", 14: "lag_14d_boardings", 21: "lag_21d_boardings", 28: "lag_28d_boardings"}


def _contract_payload(names=EXPECTED_NAMES):
    return {
        "contract_version": "controlled-test",
        "target": "rides",
        "selected_policy": "P2",
        "reporting_delay_days": 1,
        "demand_features_p2": list(names),
        "demand_features_p1": list(names[:-1]),
    }


def _raw_row(route: str, day: date, rides: int) -> tuple[str, str, str, str]:
    return route, day.strftime("%m/%d/%Y"), "W", f"{rides:,}"


def _base_rows(route: str = "1", *, omit=(), values=None, extra=()):
    values = values or EXPECTED_LAGS
    rows = [
        _raw_row(route, LAG_DATES[lag], values[lag])
        for lag in ALL_LAGS
        if lag not in omit
    ]
    rows.extend(extra)
    return rows


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build_service(tmp_path: Path, history_rows, routes=KNOWN_ROUTES):
    artifact_dir = tmp_path / "artifacts"
    processed_dir = tmp_path / "processed"
    history_dir = tmp_path / "history"
    for directory in (artifact_dir, processed_dir, history_dir):
        directory.mkdir()

    contract_path = artifact_dir / "feature_contract.json"
    contract_path.write_text(json.dumps(_contract_payload()), encoding="utf-8")

    manifest_path = processed_dir / "preprocessing_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {"frozen_target_window": {"start": "2024-08-01", "end": "2026-07-31"}}
        ),
        encoding="utf-8",
    )

    catalog_path = processed_dir / "p2.csv"
    with catalog_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["route", "date", "split"])
        for route in routes:
            writer.writerow([route, "2025-01-06", "train"])

    history_path = history_dir / "cta.csv"
    with history_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["route", "date", "daytype", "rides"])
        writer.writerows(history_rows)

    settings = replace(
        get_settings(),
        artifact_root=artifact_dir,
        feature_contract="feature_contract.json",
        cta_processed_dir=processed_dir,
        preprocessing_manifest="preprocessing_manifest.json",
        p2_features_file="p2.csv",
        history_root=history_dir,
        history_file="cta.csv",
    )
    service = HistoricalFeatureService.from_settings(settings)
    paths = {
        "contract": contract_path,
        "manifest": manifest_path,
        "routes": catalog_path,
        "history": history_path,
    }
    return service, paths


def test_exact_route_and_date_matching(tmp_path: Path) -> None:
    rows = _base_rows(
        extra=[
            _raw_row("2", LAG_DATES[1], 99999),
            _raw_row("1", TARGET - timedelta(days=2), 88888),
        ]
    )
    service, _ = _build_service(tmp_path, rows)

    result = service.generate("1", TARGET)

    assert result.status == "ok"
    assert result.features is not None
    assert result.features["lag_1d_boardings"] == 1101.0
    assert 99999.0 not in result.features.values()
    assert 88888.0 not in result.features.values()


def test_valid_zero_ridership_is_preserved(tmp_path: Path) -> None:
    rows = _base_rows(values={**EXPECTED_LAGS, 1: 0})
    service, _ = _build_service(tmp_path, rows)

    result = service.generate("1", TARGET)

    assert result.status == "ok"
    assert result.features is not None
    assert result.features["lag_1d_boardings"] == 0.0


def test_missing_exact_date_observation_withholds_without_zero_substitution(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows(omit=(1,)))

    result = service.generate("1", TARGET)

    assert result.is_withheld
    assert result.features is None
    assert result.withhold_reason == "lag_1d_boardings"


def test_all_five_lag_values_use_exact_dates(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows())

    result = service.generate("1", TARGET)

    assert result.status == "ok"
    assert result.features is not None
    for lag, value in EXPECTED_LAGS.items():
        assert result.features[LAG_KEYS[lag]] == float(value)


def test_p2_fills_only_missing_28_day_lag_from_donor_mean(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows(omit=(28,)))

    result = service.generate("1", TARGET)

    assert result.status == "ok"
    assert result.features is not None
    assert result.features["lag_28d_boardings"] == 1114.0
    assert result.features["lag_28_available"] == 0
    assert result.features["seasonal_lag_observations"] == 3
    assert result.features["past_four_same_weekdays_mean"] == 1114.0


def test_p2_availability_flag_is_one_for_original_28_day_lag(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows())

    result = service.generate("1", TARGET)

    assert result.status == "ok"
    assert result.features is not None
    assert result.features["lag_28d_boardings"] == 1128.0
    assert result.features["lag_28_available"] == 1
    assert result.features["seasonal_lag_observations"] == 4
    assert result.features["past_four_same_weekdays_mean"] == 1117.5


def test_missing_donor_withholds(tmp_path: Path) -> None:
    rows = [_raw_row("1", LAG_DATES[1], 1101)]
    service, _ = _build_service(tmp_path, rows)

    result = service.generate("1", TARGET)

    assert result.is_withheld
    assert result.withhold_reason is not None
    assert "lag_7d_boardings" in result.withhold_reason
    assert "lag_14d_boardings" in result.withhold_reason
    assert "lag_21d_boardings" in result.withhold_reason
    assert NO_DONOR_REASON in result.withhold_reason


def test_missing_required_lag_withholds(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows(omit=(21,)))

    result = service.generate("1", TARGET)

    assert result.is_withheld
    assert result.withhold_reason == "lag_21d_boardings"


def test_unknown_route_is_explicitly_withheld(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows(route="999"))

    result = service.generate("999", TARGET)

    assert result.is_withheld
    assert result.withhold_reason == UNSUPPORTED_ROUTE


def test_target_date_observation_is_not_used_as_history(tmp_path: Path) -> None:
    rows = _base_rows(extra=[_raw_row("1", TARGET, 999999)])
    service, _ = _build_service(tmp_path, rows)

    result = service.generate("1", TARGET)

    assert result.status == "ok"
    assert result.features is not None
    assert result.features["lag_1d_boardings"] == 1101.0
    assert 999999.0 not in result.features.values()


def test_future_observation_is_not_used_for_missing_lag(tmp_path: Path) -> None:
    rows = _base_rows(
        omit=(1,),
        extra=[_raw_row("1", TARGET + timedelta(days=1), 777777)],
    )
    service, _ = _build_service(tmp_path, rows)

    result = service.generate("1", TARGET)

    assert result.is_withheld
    assert result.withhold_reason == "lag_1d_boardings"


def test_out_of_range_dates_are_rejected(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows())

    for bad_date in ("2024-07-31", "2026-08-01"):
        with pytest.raises(ValueError, match="outside frozen coverage"):
            service.generate("1", bad_date)


def test_invalid_date_format_is_rejected(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows())

    with pytest.raises(ValueError):
        service.generate("1", "07/30/2026")


def test_exact_twelve_feature_count_and_order(tmp_path: Path) -> None:
    service, _ = _build_service(tmp_path, _base_rows())

    result = service.generate("1", TARGET)

    assert service.contract.names == EXPECTED_NAMES
    assert result.status == "ok"
    assert result.features is not None
    assert tuple(result.features.keys()) == EXPECTED_NAMES
    assert len(result.features) == 12


def test_no_target_leakage_fields_or_values(tmp_path: Path) -> None:
    rows = _base_rows(extra=[_raw_row("1", TARGET, 555555)])
    service, _ = _build_service(tmp_path, rows)

    result = service.generate("1", TARGET)

    assert result.features is not None
    assert not {"rides", "date", "target", "same_day_rides"} & set(result.features)
    assert 555555.0 not in result.features.values()


def test_source_files_are_not_modified(tmp_path: Path) -> None:
    service, paths = _build_service(tmp_path, _base_rows())
    before = {name: _sha256(path) for name, path in paths.items()}
    before_names = {path.name for path in paths.values()}

    service.generate("1", TARGET)

    after = {name: _sha256(path) for name, path in paths.items()}
    after_names = {path.name for path in paths.values()}
    assert after == before
    assert after_names == before_names


def test_contract_rejects_thirteenth_feature(tmp_path: Path) -> None:
    bad_names = EXPECTED_NAMES + ("scheduled_trips",)
    bad_path = tmp_path / "bad_contract.json"
    bad_path.write_text(json.dumps(_contract_payload(bad_names)), encoding="utf-8")

    with pytest.raises(ValueError, match="exactly 12"):
        FeatureContract.from_json(bad_path)
