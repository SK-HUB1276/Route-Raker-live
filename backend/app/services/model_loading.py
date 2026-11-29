"""Read-only loading and readiness verification for the selected P2 model.

Phase 4B.1 loads only ``p2_rf_demand.joblib`` and the explicitly approved
``serving_bundle.joblib`` metadata object. The artifact hashes, filenames,
feature order, object types, and runtime are verified before the loaded object
is exposed for future API integration.

This service never calls ``predict()``, never writes to the artifact root, and
does not cache the loaded model process-wide.
"""

from __future__ import annotations

import hashlib
import json
import platform
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version as package_version
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

import joblib
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.utils.validation import check_is_fitted

from ..core.config import Settings
from .contract import FeatureContract

MODEL_FILENAME = "p2_rf_demand.joblib"
BUNDLE_FILENAME = "serving_bundle.joblib"
CONTRACT_FILENAME = "feature_contract.json"

EXPECTED_FEATURES: tuple[str, ...] = (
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

EXPECTED_MODEL_SHA256 = "964cbfc19718a11a8acfe8d907003437a3a9f21aa80594d0a73592f616704db1"
EXPECTED_BUNDLE_SHA256 = "568b315cd8425f476f1f1801be87e9c4bd9ef569f96499cb310d5b4a4ba73991"
EXPECTED_CONTRACT_SHA256 = "31bcd88a94eca94ef64bd9f0fb1e8a15d9bd60e87c859ade9ec21a82307aca86"
EXPECTED_MODEL_SIZE = 9_620_586
EXPECTED_BUNDLE_SIZE = 1_171

EXPECTED_CONTRACT_VERSION = "cta_v38_ml_v1"
EXPECTED_BUNDLE_VERSION = "cta_v38_serving_v1"
EXPECTED_SELECTED_METHOD = "p2_rf_demand"
EXPECTED_SELECTED_POLICY = "P2"
EXPECTED_PIPELINE_STEPS: tuple[str, ...] = ("preprocess", "model")
EXPECTED_TRANSFORMERS: tuple[str, ...] = ("route", "numeric")
EXPECTED_RF_PARAMS: Mapping[str, Any] = MappingProxyType(
    {
        "n_estimators": 100,
        "max_depth": 16,
        "min_samples_leaf": 10,
        "random_state": 42,
        "n_jobs": 2,
    }
)
EXPECTED_DEPENDENCIES: Mapping[str, str] = MappingProxyType(
    {
        "sklearn": "1.9.1",
        "pandas": "3.1.1",
        "numpy": "2.5.4",
        "python": "3.15.2",
    }
)
LOADER_JOBLIB_VERSION = "1.6.0"
HASH_CHUNK_BYTES = 1024 * 1024


class ModelLoadError(ValueError):
    """Raised when a read-only model load fails closed."""


@dataclass(frozen=True)
class RuntimeVersions:
    """Installed runtime versions observed during an actual load attempt."""

    python: str
    sklearn: str
    numpy: str
    pandas: str
    joblib: str

    def as_mapping(self) -> Mapping[str, str]:
        return MappingProxyType(
            {
                "python": self.python,
                "sklearn": self.sklearn,
                "numpy": self.numpy,
                "pandas": self.pandas,
                "joblib": self.joblib,
            }
        )


@dataclass(frozen=True)
class ModelArtifactSettings:
    """Explicit, verifiable inputs for one read-only load.

    ``from_settings()`` produces the production value from ``Settings``. Tests
    construct this dataclass directly so controlled fixtures can supply their
    own expected hashes while exercising the same verification path.
    """

    artifact_root: Path
    expected_model_sha256: str = EXPECTED_MODEL_SHA256
    expected_bundle_sha256: str = EXPECTED_BUNDLE_SHA256
    expected_contract_sha256: str = EXPECTED_CONTRACT_SHA256
    expected_model_size: int | None = EXPECTED_MODEL_SIZE
    expected_bundle_size: int | None = EXPECTED_BUNDLE_SIZE
    model_file: str = MODEL_FILENAME
    serving_bundle_file: str = BUNDLE_FILENAME
    feature_contract_file: str = CONTRACT_FILENAME

    @classmethod
    def from_settings(cls, settings: Settings) -> "ModelArtifactSettings":
        if settings.artifact_root is None:
            raise ModelLoadError("frozen artifact root is not configured")

        configured = {
            "model_file": settings.model_file,
            "serving_bundle": settings.serving_bundle,
            "feature_contract": settings.feature_contract,
        }
        expected = {
            "model_file": MODEL_FILENAME,
            "serving_bundle": BUNDLE_FILENAME,
            "feature_contract": CONTRACT_FILENAME,
        }
        for key, actual in configured.items():
            if actual != expected[key]:
                raise ModelLoadError(
                    f"unexpected configured artifact name for {key}: "
                    f"expected {expected[key]!r}, got {actual!r}"
                )

        return cls(artifact_root=settings.artifact_root)


@dataclass(frozen=True)
class ServingBundleMetadata:
    """Validated metadata from the explicitly approved serving bundle."""

    bundle_version: str
    selected_method: str
    selected_policy: str
    pipeline_file: str
    feature_columns: tuple[str, ...]
    required_fields: tuple[str, ...]
    reporting_delay_days: int
    schedule_inputs_required: bool
    sklearn_version: str


@dataclass(frozen=True)
class ModelReadiness:
    """Service-level readiness result for future API integration."""

    ready: bool
    artifact_root: Path
    pipeline: Pipeline
    contract: FeatureContract
    bundle: ServingBundleMetadata
    runtime: RuntimeVersions
    checks: Mapping[str, bool]
    model_sha256: str
    bundle_sha256: str
    contract_sha256: str

    def as_mapping(self) -> Mapping[str, Any]:
        """Return a serializable readiness view without exposing the pipeline."""
        return MappingProxyType(
            {
                "ready": self.ready,
                "artifact_root": str(self.artifact_root),
                "selected_model": EXPECTED_SELECTED_METHOD,
                "feature_names": list(self.contract.names),
                "runtime": dict(self.runtime.as_mapping()),
                "checks": dict(self.checks),
                "model_sha256": self.model_sha256,
                "bundle_sha256": self.bundle_sha256,
                "contract_sha256": self.contract_sha256,
            }
        )


def _sha256_and_size(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _verify_hash(
    path: Path,
    role: str,
    expected_sha256: str,
    expected_size: int | None = None,
) -> str:
    actual_sha256, actual_size = _sha256_and_size(path)
    if actual_sha256 != expected_sha256.lower():
        raise ModelLoadError(
            f"{role} SHA256 mismatch: expected {expected_sha256}, got {actual_sha256}"
        )
    if expected_size is not None and actual_size != expected_size:
        raise ModelLoadError(
            f"{role} size mismatch: expected {expected_size}, got {actual_size}"
        )
    return actual_sha256


def _resolve_artifact(root: Path, filename: str, role: str) -> Path:
    try:
        resolved_root = root.expanduser().resolve(strict=True)
    except OSError as exc:
        raise ModelLoadError(f"frozen artifact root is unavailable: {root}") from exc
    if not resolved_root.is_dir():
        raise ModelLoadError(f"frozen artifact root is not a directory: {resolved_root}")

    candidate = resolved_root / filename
    try:
        resolved = candidate.resolve(strict=True)
    except (FileNotFoundError, OSError) as exc:
        raise ModelLoadError(f"{role} artifact is missing: {candidate}") from exc

    if resolved.parent != resolved_root:
        raise ModelLoadError(
            f"{role} artifact resolves outside frozen artifact root: {resolved}"
        )
    if candidate.is_symlink():
        raise ModelLoadError(f"{role} artifact must not be a symlink: {candidate}")
    if Path(filename).is_absolute() or Path(filename).name != filename:
        raise ModelLoadError(f"{role} filename must be a plain artifact name: {filename!r}")
    if not resolved.is_file():
        raise ModelLoadError(f"{role} artifact is not a regular file: {resolved}")
    return resolved


def _read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ModelLoadError("feature contract JSON must contain an object")
    return payload


def _current_runtime() -> RuntimeVersions:
    package_versions: dict[str, str] = {}
    for package in ("scikit-learn", "numpy", "pandas", "joblib"):
        try:
            package_versions[package] = package_version(package)
        except PackageNotFoundError as exc:
            raise ModelLoadError(f"required runtime package is missing: {package}") from exc
    return RuntimeVersions(
        python=platform.python_version(),
        sklearn=package_versions["scikit-learn"],
        numpy=package_versions["numpy"],
        pandas=package_versions["pandas"],
        joblib=package_versions["joblib"],
    )


def _verify_runtime(runtime: RuntimeVersions, contract_payload: Mapping[str, Any]) -> None:
    dependencies = contract_payload.get("artifact_dependencies")
    if not isinstance(dependencies, dict):
        raise ModelLoadError("feature contract is missing artifact_dependencies")
    if dict(dependencies) != dict(EXPECTED_DEPENDENCIES):
        raise ModelLoadError(
            "artifact dependency mismatch: "
            f"expected {dict(EXPECTED_DEPENDENCIES)}, got {dict(dependencies)}"
        )

    actual = dict(runtime.as_mapping())
    actual["joblib"] = runtime.joblib
    expected_installed = dict(EXPECTED_DEPENDENCIES)
    expected_installed["joblib"] = LOADER_JOBLIB_VERSION
    for name, expected in expected_installed.items():
        if actual.get(name) != expected:
            raise ModelLoadError(
                f"runtime dependency mismatch for {name}: expected {expected}, got {actual.get(name)}"
            )


def _load_joblib(path: Path) -> Any:
    """Deserialize from a read-only file handle; never mmap or write."""
    with path.open("rb") as handle:
        return joblib.load(handle)


def _as_string_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise ModelLoadError(f"serving bundle field {field_name} must be a list of names")
    return tuple(str(item) for item in value)


def _verify_bundle_payload(payload: Any) -> ServingBundleMetadata:
    if not isinstance(payload, dict):
        raise ModelLoadError("serving bundle must deserialize to a mapping")

    metadata = ServingBundleMetadata(
        bundle_version=str(payload.get("bundle_version", "")),
        selected_method=str(payload.get("selected_method", "")),
        selected_policy=str(payload.get("selected_policy", "")),
        pipeline_file=str(payload.get("pipeline_file", "")),
        feature_columns=_as_string_tuple(payload.get("feature_columns"), "feature_columns"),
        required_fields=_as_string_tuple(payload.get("required_fields"), "required_fields"),
        reporting_delay_days=payload.get("reporting_delay_days"),  # type: ignore[arg-type]
        schedule_inputs_required=payload.get("schedule_inputs_required"),  # type: ignore[arg-type]
        sklearn_version=str(payload.get("sklearn_version", "")),
    )

    if metadata.bundle_version != EXPECTED_BUNDLE_VERSION:
        raise ModelLoadError(f"unexpected serving bundle version: {metadata.bundle_version}")
    if metadata.selected_method != EXPECTED_SELECTED_METHOD:
        raise ModelLoadError(f"unexpected selected method: {metadata.selected_method}")
    if metadata.selected_policy != EXPECTED_SELECTED_POLICY:
        raise ModelLoadError(f"unexpected selected policy: {metadata.selected_policy}")
    if metadata.pipeline_file != MODEL_FILENAME:
        raise ModelLoadError(f"unexpected pipeline file in serving bundle: {metadata.pipeline_file}")
    if metadata.feature_columns != EXPECTED_FEATURES:
        raise ModelLoadError("serving bundle feature_columns do not match the contract order")
    if metadata.required_fields != EXPECTED_FEATURES:
        raise ModelLoadError("serving bundle required_fields do not match the contract order")
    if metadata.reporting_delay_days != 1:
        raise ModelLoadError("serving bundle reporting delay must be exactly one day")
    if metadata.schedule_inputs_required is not False:
        raise ModelLoadError("selected demand model must not require schedule inputs")
    if metadata.sklearn_version != str(EXPECTED_DEPENDENCIES["sklearn"]):
        raise ModelLoadError(f"unexpected bundle sklearn version: {metadata.sklearn_version}")
    return metadata


def _assert_fitted(*objects: Any) -> None:
    for obj in objects:
        try:
            check_is_fitted(obj)
        except Exception as exc:
            raise ModelLoadError(f"model is not ready: {type(obj).__name__} is not fitted") from exc


def _verify_pipeline(pipeline: Any, contract: FeatureContract) -> None:
    if not isinstance(pipeline, Pipeline):
        raise ModelLoadError(
            f"model object must be sklearn.pipeline.Pipeline, got {type(pipeline).__name__}"
        )

    step_names = tuple(name for name, _ in pipeline.steps)
    if step_names != EXPECTED_PIPELINE_STEPS:
        raise ModelLoadError(f"unexpected pipeline steps: {step_names}")

    preprocess = pipeline.named_steps["preprocess"]
    estimator = pipeline.named_steps["model"]
    if not isinstance(preprocess, ColumnTransformer):
        raise ModelLoadError(
            f"preprocess object must be ColumnTransformer, got {type(preprocess).__name__}"
        )
    if not isinstance(estimator, RandomForestRegressor):
        raise ModelLoadError(
            f"estimator must be RandomForestRegressor, got {type(estimator).__name__}"
        )

    raw_transformers = list(preprocess.transformers)
    transformer_names = tuple(item[0] for item in raw_transformers)
    if transformer_names != EXPECTED_TRANSFORMERS:
        raise ModelLoadError(f"unexpected preprocessing transformers: {transformer_names}")

    transformer_objects = {item[0]: item[1] for item in raw_transformers}
    transformer_columns = {
        item[0]: tuple(str(column) for column in item[2]) for item in raw_transformers
    }
    if transformer_columns.get("route") != ("route",):
        raise ModelLoadError("route transformer must receive only the route feature")
    if transformer_columns.get("numeric") != EXPECTED_FEATURES[1:]:
        raise ModelLoadError("numeric transformer columns do not match the contract order")

    route_encoder = transformer_objects["route"]
    numeric_scaler = transformer_objects["numeric"]
    if not isinstance(route_encoder, OneHotEncoder):
        raise ModelLoadError(
            f"route transformer must be OneHotEncoder, got {type(route_encoder).__name__}"
        )
    if not isinstance(numeric_scaler, StandardScaler):
        raise ModelLoadError(
            f"numeric transformer must be StandardScaler, got {type(numeric_scaler).__name__}"
        )
    if route_encoder.handle_unknown != "ignore":
        raise ModelLoadError("route encoder must use handle_unknown='ignore'")
    if route_encoder.sparse_output is not False:
        raise ModelLoadError("route encoder must use sparse_output=False")

    for name, expected in EXPECTED_RF_PARAMS.items():
        actual = getattr(estimator, name, None)
        if actual != expected:
            raise ModelLoadError(
                f"unexpected RandomForestRegressor {name}: expected {expected}, got {actual}"
            )

    actual_names = tuple(str(name) for name in getattr(pipeline, "feature_names_in_", ()))
    if actual_names != contract.names:
        raise ModelLoadError(
            "pipeline feature_names_in_ do not match the contract order: "
            f"expected {contract.names}, got {actual_names}"
        )
    if getattr(pipeline, "n_features_in_", None) != len(EXPECTED_FEATURES):
        raise ModelLoadError("pipeline does not expose exactly 12 input features")

    fitted_by_name = {item[0]: item[1] for item in getattr(preprocess, "transformers_", ())}
    fitted_route = fitted_by_name.get("route")
    fitted_numeric = fitted_by_name.get("numeric")
    if not isinstance(fitted_route, OneHotEncoder) or not isinstance(fitted_numeric, StandardScaler):
        raise ModelLoadError("preprocessing transformers are not fitted")
    _assert_fitted(pipeline, preprocess, fitted_route, fitted_numeric, estimator)
    if len(estimator.estimators_) != EXPECTED_RF_PARAMS["n_estimators"]:
        raise ModelLoadError("RandomForestRegressor is missing fitted trees")


def load_model_read_only(settings: Settings | ModelArtifactSettings) -> ModelReadiness:
    """Verify and load the selected model without generating predictions.

    The returned readiness object exposes the verified pipeline for future API
    integration. Callers must not use it to generate forecasts until a separate
    Phase 4B.2 authorization explicitly approves prediction behavior.
    """
    artifact_settings = (
        settings
        if isinstance(settings, ModelArtifactSettings)
        else ModelArtifactSettings.from_settings(settings)
    )

    root = artifact_settings.artifact_root
    model_path = _resolve_artifact(root, artifact_settings.model_file, "selected model")
    bundle_path = _resolve_artifact(root, artifact_settings.serving_bundle_file, "serving bundle")
    contract_path = _resolve_artifact(root, artifact_settings.feature_contract_file, "feature contract")

    model_sha256 = _verify_hash(
        model_path,
        "selected model",
        artifact_settings.expected_model_sha256,
        artifact_settings.expected_model_size,
    )
    bundle_sha256 = _verify_hash(
        bundle_path,
        "serving bundle",
        artifact_settings.expected_bundle_sha256,
        artifact_settings.expected_bundle_size,
    )
    contract_sha256 = _verify_hash(
        contract_path,
        "feature contract",
        artifact_settings.expected_contract_sha256,
    )

    contract_payload = _read_json(contract_path)
    contract = FeatureContract.from_json(contract_path)
    if contract.contract_version != EXPECTED_CONTRACT_VERSION:
        raise ModelLoadError(f"unexpected contract version: {contract.contract_version}")
    if contract.names != EXPECTED_FEATURES:
        raise ModelLoadError("feature contract order does not match the approved 12-feature order")

    runtime = _current_runtime()
    _verify_runtime(runtime, contract_payload)

    bundle = _verify_bundle_payload(_load_joblib(bundle_path))
    pipeline = _load_joblib(model_path)
    _verify_pipeline(pipeline, contract)

    if _sha256_and_size(model_path)[0] != model_sha256:
        raise ModelLoadError("selected model hash changed during load")
    if _sha256_and_size(bundle_path)[0] != bundle_sha256:
        raise ModelLoadError("serving bundle hash changed during load")
    if _sha256_and_size(contract_path)[0] != contract_sha256:
        raise ModelLoadError("feature contract hash changed during load")

    checks = {
        "paths_inside_frozen_root": True,
        "hashes_verified_before_load": True,
        "contract_verified": True,
        "runtime_compatible": True,
        "bundle_metadata_verified": True,
        "model_and_preprocessing_types_verified": True,
        "feature_names_and_order_verified": True,
        "model_ready": True,
        "hashes_verified_after_load": True,
    }
    return ModelReadiness(
        ready=all(checks.values()),
        artifact_root=root.resolve(strict=True),
        pipeline=pipeline,
        contract=contract,
        bundle=bundle,
        runtime=runtime,
        checks=MappingProxyType(checks),
        model_sha256=model_sha256,
        bundle_sha256=bundle_sha256,
        contract_sha256=contract_sha256,
    )
