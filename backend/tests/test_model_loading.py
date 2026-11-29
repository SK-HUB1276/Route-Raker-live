"""Read-only model-loading tests using controlled temporary fixtures.

The frozen selected model is loaded only by the explicit opt-in test at the
bottom of this file. Default test runs never deserialize frozen artifacts.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from app.core.config import get_settings
from app.services import model_loading
from app.services.model_loading import (
    BUNDLE_FILENAME,
    CONTRACT_FILENAME,
    EXPECTED_FEATURES,
    MODEL_FILENAME,
    ModelArtifactSettings,
    ModelLoadError,
    load_model_read_only,
)

RF_PARAMS = {
    "n_estimators": 100,
    "max_depth": 16,
    "min_samples_leaf": 10,
    "random_state": 42,
    "n_jobs": 2,
}
SOURCE_HASH = "d61fd1b1c99571140a66f3ff98cf78968a489127ee122191c7433cf75321d09d"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dump_bytes(obj: Any) -> bytes:
    buffer = io.BytesIO()
    joblib.dump(obj, buffer)
    return buffer.getvalue()


@pytest.fixture(scope="module")
def fitted_pipeline_bytes() -> bytes:
    """Build one synthetic fitted pipeline for all temporary fixtures."""
    rows: list[dict[str, Any]] = []
    for index in range(24):
        rows.append(
            {
                "route": str(1 + index % 3),
                "day_of_week": index % 7,
                "month": 1 + index % 12,
                "is_weekend": int(index % 7 in (5, 6)),
                "lag_1d_boardings": float(100 + index),
                "lag_7d_boardings": float(110 + index),
                "lag_14d_boardings": float(120 + index),
                "lag_21d_boardings": float(130 + index),
                "lag_28d_boardings": float(140 + index),
                "seasonal_lag_observations": 4,
                "past_four_same_weekdays_mean": float(125 + index),
                "lag_28_available": index % 2,
            }
        )
    frame = pd.DataFrame(rows, columns=list(EXPECTED_FEATURES))
    numeric = list(EXPECTED_FEATURES[1:])
    pipeline = Pipeline(
        [
            (
                "preprocess",
                ColumnTransformer(
                    [
                        (
                            "route",
                            OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                            ["route"],
                        ),
                        ("numeric", StandardScaler(), numeric),
                    ]
                ),
            ),
            ("model", RandomForestRegressor(**RF_PARAMS)),
        ]
    )
    pipeline.fit(frame, np.linspace(100.0, 300.0, len(frame)))
    return _dump_bytes(pipeline)


def _contract_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "contract_version": "cta_v38_ml_v1",
        "target": "rides",
        "selected_policy": "P2",
        "reporting_delay_days": 1,
        "demand_features_p2": list(EXPECTED_FEATURES),
        "artifact_dependencies": {
            "sklearn": "1.9.1",
            "pandas": "3.1.1",
            "numpy": "2.5.4",
            "python": "3.15.2",
        },
    }
    payload.update(overrides)
    return payload


def _bundle_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "bundle_version": "cta_v38_serving_v1",
        "selected_method": "p2_rf_demand",
        "selected_policy": "P2",
        "pipeline_file": MODEL_FILENAME,
        "feature_columns": list(EXPECTED_FEATURES),
        "required_fields": list(EXPECTED_FEATURES),
        "training_end": "2026-03-31",
        "validation_range": "2026-04-01 to 2026-05-31",
        "test_range": "2026-06-01 to 2026-07-31",
        "reporting_delay_days": 1,
        "schedule_inputs_required": False,
        "sklearn_version": "1.9.1",
        "source_ridership_sha256": SOURCE_HASH,
    }
    payload.update(overrides)
    return payload


def _write_artifacts(
    root: Path,
    pipeline_bytes: bytes,
    *,
    contract_payload: dict[str, Any] | None = None,
    bundle_payload: dict[str, Any] | None = None,
) -> dict[str, Path]:
    root.mkdir(parents=True, exist_ok=True)
    paths = {
        "model": root / MODEL_FILENAME,
        "bundle": root / BUNDLE_FILENAME,
        "contract": root / CONTRACT_FILENAME,
    }
    paths["model"].write_bytes(pipeline_bytes)
    joblib.dump(bundle_payload or _bundle_payload(), paths["bundle"])
    paths["contract"].write_text(
        json.dumps(contract_payload or _contract_payload()), encoding="utf-8"
    )
    return paths


def _settings_for(paths: dict[str, Path], **overrides: Any) -> ModelArtifactSettings:
    values: dict[str, Any] = {
        "artifact_root": paths["model"].parent,
        "expected_model_sha256": _sha256(paths["model"]),
        "expected_bundle_sha256": _sha256(paths["bundle"]),
        "expected_contract_sha256": _sha256(paths["contract"]),
        "expected_model_size": paths["model"].stat().st_size,
        "expected_bundle_size": paths["bundle"].stat().st_size,
    }
    values.update(overrides)
    return ModelArtifactSettings(**values)


def test_successful_read_only_load_exposes_readiness(tmp_path, fitted_pipeline_bytes, monkeypatch):
    root = tmp_path / "artifacts"
    paths = _write_artifacts(root, fitted_pipeline_bytes)
    settings = _settings_for(paths)
    before = {name: _sha256(path) for name, path in paths.items()}

    loaded: list[str] = []
    original_load = model_loading._load_joblib

    def recording_load(path: Path) -> Any:
        loaded.append(Path(path).name)
        return original_load(path)

    monkeypatch.setattr(model_loading, "_load_joblib", recording_load)
    result = load_model_read_only(settings)

    assert result.ready is True
    assert all(result.checks.values())
    assert result.as_mapping()["selected_model"] == "p2_rf_demand"
    assert result.as_mapping()["feature_names"] == list(EXPECTED_FEATURES)
    assert result.contract.names == EXPECTED_FEATURES
    assert result.bundle.feature_columns == EXPECTED_FEATURES
    assert result.runtime.python == "3.15.2"
    assert result.runtime.sklearn == "1.9.1"
    assert loaded == [BUNDLE_FILENAME, MODEL_FILENAME]

    after = {name: _sha256(path) for name, path in paths.items()}
    assert after == before


def test_model_hash_mismatch_fails_closed(tmp_path, fitted_pipeline_bytes):
    paths = _write_artifacts(tmp_path / "artifacts", fitted_pipeline_bytes)
    settings = _settings_for(paths)
    paths["model"].write_bytes(paths["model"].read_bytes() + b"\n")

    with pytest.raises(ModelLoadError, match="selected model SHA256 mismatch"):
        load_model_read_only(settings)


def test_bundle_hash_mismatch_fails_closed(tmp_path, fitted_pipeline_bytes):
    paths = _write_artifacts(tmp_path / "artifacts", fitted_pipeline_bytes)
    settings = _settings_for(paths)
    paths["bundle"].write_bytes(paths["bundle"].read_bytes() + b"\n")

    with pytest.raises(ModelLoadError, match="serving bundle SHA256 mismatch"):
        load_model_read_only(settings)


def test_contract_hash_mismatch_fails_closed(tmp_path, fitted_pipeline_bytes):
    paths = _write_artifacts(tmp_path / "artifacts", fitted_pipeline_bytes)
    settings = _settings_for(paths)
    paths["contract"].write_text(paths["contract"].read_text(encoding="utf-8") + "\n")

    with pytest.raises(ModelLoadError, match="feature contract SHA256 mismatch"):
        load_model_read_only(settings)


def test_path_escape_outside_frozen_root_is_rejected(tmp_path, fitted_pipeline_bytes):
    root = tmp_path / "artifacts"
    paths = _write_artifacts(root, fitted_pipeline_bytes)
    outside = tmp_path / "outside.joblib"
    outside.write_bytes(fitted_pipeline_bytes)

    settings = _settings_for(
        paths,
        model_file="../outside.joblib",
        expected_model_sha256=_sha256(outside),
        expected_model_size=outside.stat().st_size,
    )

    with pytest.raises(ModelLoadError, match="resolves outside frozen artifact root"):
        load_model_read_only(settings)


@pytest.mark.parametrize(
    "field,value",
    [
        ("model_file", "p1_rf_demand.joblib"),
        ("serving_bundle", "old_serving_bundle.joblib"),
        ("feature_contract", "other_contract.json"),
    ],
)
def test_unexpected_configured_artifact_name_is_rejected(field: str, value: str):
    settings = replace(get_settings(), artifact_root=Path("D:/unused"), **{field: value})

    with pytest.raises(ModelLoadError, match="unexpected configured artifact name"):
        ModelArtifactSettings.from_settings(settings)


def test_missing_serving_bundle_is_rejected(tmp_path, fitted_pipeline_bytes):
    paths = _write_artifacts(tmp_path / "artifacts", fitted_pipeline_bytes)
    settings = _settings_for(paths)
    paths["bundle"].unlink()

    with pytest.raises(ModelLoadError, match="serving bundle artifact is missing"):
        load_model_read_only(settings)


def test_wrong_feature_order_is_rejected(tmp_path, fitted_pipeline_bytes):
    reordered = list(EXPECTED_FEATURES)
    reordered[-1], reordered[-2] = reordered[-2], reordered[-1]
    paths = _write_artifacts(
        tmp_path / "artifacts",
        fitted_pipeline_bytes,
        contract_payload=_contract_payload(demand_features_p2=reordered),
    )

    with pytest.raises(ModelLoadError, match="feature contract order"):
        load_model_read_only(_settings_for(paths))


def test_wrong_bundle_feature_order_is_rejected(tmp_path, fitted_pipeline_bytes):
    reordered = list(EXPECTED_FEATURES)
    reordered[-1], reordered[-2] = reordered[-2], reordered[-1]
    paths = _write_artifacts(
        tmp_path / "artifacts",
        fitted_pipeline_bytes,
        bundle_payload=_bundle_payload(feature_columns=reordered),
    )

    with pytest.raises(ModelLoadError, match="feature_columns do not match"):
        load_model_read_only(_settings_for(paths))


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("selected_method", "p1_rf_demand", "unexpected selected method"),
        ("selected_policy", "P1", "unexpected selected policy"),
        ("pipeline_file", "p1_rf_demand.joblib", "unexpected pipeline file"),
    ],
)
def test_wrong_bundle_selection_is_rejected(
    tmp_path, fitted_pipeline_bytes, field: str, value: str, message: str
):
    paths = _write_artifacts(
        tmp_path / "artifacts",
        fitted_pipeline_bytes,
        bundle_payload=_bundle_payload(**{field: value}),
    )

    with pytest.raises(ModelLoadError, match=message):
        load_model_read_only(_settings_for(paths))


def test_contract_dependency_mismatch_is_rejected(tmp_path, fitted_pipeline_bytes):
    dependencies = {
        "sklearn": "1.8.2",
        "pandas": "3.1.1",
        "numpy": "2.5.4",
        "python": "3.15.2",
    }
    paths = _write_artifacts(
        tmp_path / "artifacts",
        fitted_pipeline_bytes,
        contract_payload=_contract_payload(artifact_dependencies=dependencies),
    )

    with pytest.raises(ModelLoadError, match="artifact dependency mismatch"):
        load_model_read_only(_settings_for(paths))


def test_wrong_model_object_type_is_rejected(tmp_path, fitted_pipeline_bytes):
    paths = _write_artifacts(
        tmp_path / "artifacts",
        fitted_pipeline_bytes,
    )
    paths["model"].write_bytes(_dump_bytes({"not": "a pipeline"}))

    with pytest.raises(ModelLoadError, match="must be sklearn.pipeline.Pipeline"):
        load_model_read_only(_settings_for(paths))


def test_wrong_preprocessing_object_type_is_rejected(tmp_path, fitted_pipeline_bytes):
    bad_pipeline = Pipeline(
        [
            (
                "preprocess",
                ColumnTransformer(
                    [
                        ("route", StandardScaler(), ["route"]),
                        ("numeric", StandardScaler(), list(EXPECTED_FEATURES[1:])),
                    ]
                ),
            ),
            ("model", RandomForestRegressor(**RF_PARAMS)),
        ]
    )
    paths = _write_artifacts(tmp_path / "artifacts", _dump_bytes(bad_pipeline))

    with pytest.raises(ModelLoadError, match="route transformer must be OneHotEncoder"):
        load_model_read_only(_settings_for(paths))


def test_hash_change_during_load_is_rejected(tmp_path, fitted_pipeline_bytes, monkeypatch):
    paths = _write_artifacts(tmp_path / "artifacts", fitted_pipeline_bytes)
    settings = _settings_for(paths)
    original_load = model_loading._load_joblib

    def mutating_load(path: Path) -> Any:
        loaded = original_load(path)
        if Path(path).name == MODEL_FILENAME:
            with Path(path).open("ab") as handle:
                handle.write(b"\n")
        return loaded

    monkeypatch.setattr(model_loading, "_load_joblib", mutating_load)

    with pytest.raises(ModelLoadError, match="selected model hash changed during load"):
        load_model_read_only(settings)


@pytest.mark.skipif(
    os.getenv("ROUTERANKER_FROZEN_MODEL_LOAD") != "1",
    reason="frozen model loading verification is opt-in",
)
def test_frozen_selected_model_loads_read_only():
    """Load the approved frozen model once, with no prediction call."""
    settings = get_settings()
    if settings.artifact_root is None:
        pytest.skip("frozen artifact root is not configured")

    artifact_root = settings.artifact_root
    paths = {
        "model": artifact_root / MODEL_FILENAME,
        "bundle": artifact_root / BUNDLE_FILENAME,
        "contract": artifact_root / CONTRACT_FILENAME,
    }
    for path in paths.values():
        assert path.is_file()
    before = {name: _sha256(path) for name, path in paths.items()}

    result = load_model_read_only(settings)

    assert result.ready is True
    assert result.bundle.selected_method == "p2_rf_demand"
    assert result.bundle.selected_policy == "P2"
    assert result.contract.names == EXPECTED_FEATURES
    assert result.runtime.python == "3.15.2"
    assert result.runtime.sklearn == "1.9.1"
    assert result.model_sha256 == "964cbfc19718a11a8acfe8d907003437a3a9f21aa80594d0a73592f616704db1"
    assert result.bundle_sha256 == "568b315cd8425f476f1f1801be87e9c4bd9ef569f96499cb310d5b4a4ba73991"
    assert result.contract_sha256 == "31bcd88a94eca94ef64bd9f0fb1e8a15d9bd60e87c859ade9ec21a82307aca86"

    after = {name: _sha256(path) for name, path in paths.items()}
    assert after == before
