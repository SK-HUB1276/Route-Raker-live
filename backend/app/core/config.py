"""Environment-backed configuration for the RouteRanker API foundation."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Mapping

SERVICE_NAME = "routeranker-api"
API_VERSION = "1.0.0"
DEFAULT_API_PREFIX = "/api/v1"
DEFAULT_CORS_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
DEFAULT_SOCRATA_RESOURCE_URL = "https://data.cityofchicago.org/resource/jyb9-n7fm.json"
DEFAULT_SOCRATA_DATASET_ID = "jyb9-n7fm"
DEFAULT_CTA_TRACKER_BASE_URL = "https://www.ctabustracker.com/bustime/api/v3"
CTA_BUS_TRACKER_API_KEY_ENV = "CTA_BUS_TRACKER_API_KEY"

PROJECT_ROOT = Path(__file__).resolve().parents[3]
APP_DIR = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_RIDERSHIP_CACHE_PATH = (
    PROJECT_ROOT / "backend" / "data" / "operational" / "ridership" / "latest_cache.json"
)


def _read_env_file(path: Path) -> Mapping[str, str]:
    """Read a small KEY=VALUE .env file using only the standard library."""
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return {}

    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _is_placeholder(value: str | None) -> bool:
    if not value:
        return False
    return "UNRESOLVED" in value.upper() or ("<" in value and ">" in value)


def _optional_path(values: Mapping[str, str], key: str) -> Path | None:
    raw = values.get(key)
    if raw is None or not raw.strip():
        return None
    return Path(raw.strip()).expanduser()


def _optional_text(values: Mapping[str, str], key: str) -> str | None:
    raw = values.get(key)
    if raw is None or not raw.strip():
        return None
    return raw.strip()


def _secret_text(values: Mapping[str, str], key: str) -> str | None:
    """Read a secret while treating documented placeholders as unset."""
    raw = _optional_text(values, key)
    if raw is None or _is_placeholder(raw):
        return None
    return raw


def _normalize_prefix(raw: str) -> str:
    prefix = "/" + raw.lstrip("/")
    return prefix.rstrip("/") or "/"


def _float_setting(
    values: Mapping[str, str],
    key: str,
    default: float,
    *,
    minimum: float,
    allow_zero: bool = False,
) -> float:
    raw = _optional_text(values, key)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be numeric") from exc
    if not math.isfinite(value) or value < minimum or (value == 0 and not allow_zero):
        if allow_zero:
            raise ValueError(f"{key} must be at least {minimum}")
        raise ValueError(f"{key} must be greater than {minimum}")
    return value


def _int_setting(
    values: Mapping[str, str], key: str, default: int, *, minimum: int
) -> int:
    raw = _optional_text(values, key)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be an integer") from exc
    if value < minimum:
        raise ValueError(f"{key} must be at least {minimum}")
    return value


@dataclass(frozen=True)
class Settings:
    """Validated, environment-backed foundation settings.

    Frozen artifact and history paths are preserved as configuration only.
    This class does not open, hash, copy, or modify those paths.
    """

    api_prefix: str
    service_name: str
    version: str
    app_dir: Path
    env_file: Path
    cors_origins: tuple[str, ...]

    springboard_root: Path | None
    artifact_root: Path | None
    cta_processed_dir: Path | None
    history_root: Path | None
    operational_history_root: Path | None

    model_file: str | None
    serving_bundle: str | None
    feature_contract: str | None
    validation_report: str | None
    training_report: str | None
    validation_predictions: str | None
    test_predictions: str | None
    preprocessing_manifest: str | None
    p2_features_file: str | None
    eligibility_detail_file: str | None
    history_file: str | None
    operational_history_file: str | None

    socrata_resource_url: str
    socrata_dataset_id: str
    socrata_app_token: str | None
    socrata_timeout_seconds: float
    socrata_retries: int
    socrata_retry_backoff_seconds: float
    socrata_page_size: int
    socrata_max_pages: int
    ridership_cache_path: Path
    ridership_cache_ttl_seconds: int
    ridership_freshness_days: int

    cta_tracker_base_url: str
    cta_bus_tracker_api_key: str | None
    cta_tracker_timeout_seconds: float
    cta_tracker_retries: int
    cta_tracker_retry_backoff_seconds: float
    cta_tracker_min_request_interval_seconds: float
    cta_tracker_realtime_cache_ttl_seconds: int
    cta_tracker_reference_cache_ttl_seconds: int
    cta_tracker_vehicle_stale_seconds: int
    cta_tracker_prediction_stale_seconds: int

    analytics_cache_ttl_seconds: int = 300
    analytics_cache_max_entries: int = 32
    analytics_max_routes: int = 50
    analytics_max_points: int = 5000
    analytics_min_observation_days: int = 30
    analytics_sample_limit: int = 20

    def validate_foundation(self) -> dict[str, bool]:
        """Validate foundation invariants without touching frozen data."""
        configured_paths = [
            self.env_file,
            self.springboard_root,
            self.artifact_root,
            self.cta_processed_dir,
            self.history_root,
            self.operational_history_root,
        ]
        configured_names = [
            self.model_file,
            self.serving_bundle,
            self.feature_contract,
            self.validation_report,
            self.training_report,
            self.validation_predictions,
            self.test_predictions,
            self.preprocessing_manifest,
            self.p2_features_file,
            self.eligibility_detail_file,
            self.history_file,
            self.operational_history_file,
            *self.cors_origins,
        ]

        configuration_valid = (
            bool(self.service_name)
            and self.version == API_VERSION
            and self.api_prefix.startswith("/")
            and len(self.api_prefix) > 1
            and not any(_is_placeholder(str(value)) for value in configured_paths if value is not None)
            and not any(_is_placeholder(value) for value in configured_names if value)
            and "*" not in self.cors_origins
        )

        application_directories_valid = (
            self.app_dir.is_dir()
            and (self.app_dir / "api" / "v1").is_dir()
            and (self.app_dir.parent / "tests").is_dir()
        )

        return {
            "configuration": configuration_valid,
            "application_directories": application_directories_valid,
            "request_serving": True,
        }

    # Compatibility aliases for legacy GTFS modules. These are read-only
    # derived views and do not weaken the frozen integrity checks above.
    @property
    def DATA_RAW_DIR(self) -> Path:
        return PROJECT_ROOT / "data" / "raw"

    @property
    def DATA_PROCESSED_DIR(self) -> Path:
        return PROJECT_ROOT / "data" / "processed"

    @property
    def DATA_MODELS_DIR(self) -> Path:
        return PROJECT_ROOT / "data" / "models"

    @property
    def GTFS_ZIP_PATH(self) -> Path:
        return self.DATA_RAW_DIR / "mtc-gtfs.zip"

    @property
    def DUCKDB_PATH(self) -> Path:
        return self.DATA_PROCESSED_DIR / "routeranker.duckdb"

    @property
    def SQLITE_PATH(self) -> Path:
        return self.DATA_PROCESSED_DIR / "routeranker.db"

    @property
    def API_V1_PREFIX(self) -> str:
        return DEFAULT_API_PREFIX

    @property
    def PROJECT_NAME(self) -> str:
        return "RouteRanker API"

    @property
    def VERSION(self) -> str:
        return self.version

    @property
    def DEBUG(self) -> bool:
        return False

    @property
    def CORS_ORIGINS(self) -> tuple[str, ...]:
        return self.cors_origins

    @property
    def DEFAULT_PAGE_SIZE(self) -> int:
        return 50

    @property
    def MAX_PAGE_SIZE(self) -> int:
        return 500

    def ensure_directories(self) -> None:
        """Legacy helper. Never create directories during config import."""
        for path in (self.DATA_RAW_DIR, self.DATA_PROCESSED_DIR, self.DATA_MODELS_DIR):
            path.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_environment(cls) -> "Settings":
        env_file_value = os.getenv("ROUTERANKER_ENV_FILE")
        env_file = Path(env_file_value).expanduser() if env_file_value else DEFAULT_ENV_FILE

        values: dict[str, str] = dict(_read_env_file(env_file))
        values.update(
            {key: value for key, value in os.environ.items() if key.startswith("ROUTERANKER_")}
        )
        cta_key = os.getenv(CTA_BUS_TRACKER_API_KEY_ENV)
        if cta_key is not None:
            values[CTA_BUS_TRACKER_API_KEY_ENV] = cta_key

        raw_prefix = _optional_text(values, "ROUTERANKER_API_PREFIX") or DEFAULT_API_PREFIX
        raw_origins = _optional_text(values, "ROUTERANKER_CORS_ORIGINS")
        if raw_origins:
            origins = tuple(
                origin.strip().rstrip("/") for origin in raw_origins.split(",") if origin.strip()
            )
        else:
            origins = DEFAULT_CORS_ORIGINS

        return cls(
            api_prefix=_normalize_prefix(raw_prefix),
            service_name=SERVICE_NAME,
            version=API_VERSION,
            app_dir=APP_DIR,
            env_file=env_file,
            cors_origins=origins,
            springboard_root=_optional_path(values, "ROUTERANKER_SPRINGBOARD_ROOT"),
            artifact_root=_optional_path(values, "ROUTERANKER_ARTIFACT_ROOT"),
            cta_processed_dir=_optional_path(values, "ROUTERANKER_CTA_PROCESSED_DIR"),
            history_root=_optional_path(values, "ROUTERANKER_HISTORY_ROOT"),
            operational_history_root=_optional_path(
                values, "ROUTERANKER_OPERATIONAL_HISTORY_ROOT"
            ),
            model_file=_optional_text(values, "ROUTERANKER_MODEL_FILE"),
            serving_bundle=_optional_text(values, "ROUTERANKER_SERVING_BUNDLE"),
            feature_contract=_optional_text(values, "ROUTERANKER_FEATURE_CONTRACT"),
            validation_report=_optional_text(values, "ROUTERANKER_VALIDATION_REPORT"),
            training_report=_optional_text(values, "ROUTERANKER_TRAINING_REPORT"),
            validation_predictions=_optional_text(values, "ROUTERANKER_VALIDATION_PREDICTIONS"),
            test_predictions=_optional_text(values, "ROUTERANKER_TEST_PREDICTIONS"),
            preprocessing_manifest=_optional_text(values, "ROUTERANKER_PREPROCESSING_MANIFEST"),
            p2_features_file=_optional_text(values, "ROUTERANKER_P2_FEATURES_FILE"),
            eligibility_detail_file=_optional_text(values, "ROUTERANKER_ELIGIBILITY_DETAIL_FILE"),
            history_file=_optional_text(values, "ROUTERANKER_HISTORY_FILE"),
            operational_history_file=_optional_text(
                values, "ROUTERANKER_OPERATIONAL_HISTORY_FILE"
            ),
            socrata_resource_url=DEFAULT_SOCRATA_RESOURCE_URL,
            socrata_dataset_id=DEFAULT_SOCRATA_DATASET_ID,
            socrata_app_token=_optional_text(values, "ROUTERANKER_SOCRATA_APP_TOKEN"),
            socrata_timeout_seconds=_float_setting(
                values,
                "ROUTERANKER_SOCRATA_TIMEOUT_SECONDS",
                15.0,
                minimum=0.0,
            ),
            socrata_retries=_int_setting(
                values, "ROUTERANKER_SOCRATA_RETRIES", 2, minimum=0
            ),
            socrata_retry_backoff_seconds=_float_setting(
                values,
                "ROUTERANKER_SOCRATA_RETRY_BACKOFF_SECONDS",
                0.5,
                minimum=0.0,
                allow_zero=True,
            ),
            socrata_page_size=_int_setting(
                values, "ROUTERANKER_SOCRATA_PAGE_SIZE", 1000, minimum=1
            ),
            socrata_max_pages=_int_setting(
                values, "ROUTERANKER_SOCRATA_MAX_PAGES", 10, minimum=1
            ),
            ridership_cache_path=_optional_path(
                values, "ROUTERANKER_RIDERSHIP_CACHE_PATH"
            )
            or DEFAULT_RIDERSHIP_CACHE_PATH,
            ridership_cache_ttl_seconds=_int_setting(
                values, "ROUTERANKER_RIDERSHIP_CACHE_TTL_SECONDS", 3600, minimum=0
            ),
            ridership_freshness_days=_int_setting(
                values, "ROUTERANKER_RIDERSHIP_FRESHNESS_DAYS", 30, minimum=0
            ),
            cta_tracker_base_url=DEFAULT_CTA_TRACKER_BASE_URL,
            cta_bus_tracker_api_key=_secret_text(values, CTA_BUS_TRACKER_API_KEY_ENV),
            cta_tracker_timeout_seconds=_float_setting(
                values, "ROUTERANKER_CTA_TRACKER_TIMEOUT_SECONDS", 10.0, minimum=0.0
            ),
            cta_tracker_retries=_int_setting(
                values, "ROUTERANKER_CTA_TRACKER_RETRIES", 1, minimum=0
            ),
            cta_tracker_retry_backoff_seconds=_float_setting(
                values,
                "ROUTERANKER_CTA_TRACKER_RETRY_BACKOFF_SECONDS",
                0.5,
                minimum=0.0,
                allow_zero=True,
            ),
            cta_tracker_min_request_interval_seconds=_float_setting(
                values,
                "ROUTERANKER_CTA_TRACKER_MIN_REQUEST_INTERVAL_SECONDS",
                1.0,
                minimum=0.0,
                allow_zero=True,
            ),
            cta_tracker_realtime_cache_ttl_seconds=_int_setting(
                values, "ROUTERANKER_CTA_TRACKER_REALTIME_CACHE_TTL_SECONDS", 15, minimum=0
            ),
            cta_tracker_reference_cache_ttl_seconds=_int_setting(
                values, "ROUTERANKER_CTA_TRACKER_REFERENCE_CACHE_TTL_SECONDS", 300, minimum=0
            ),
            cta_tracker_vehicle_stale_seconds=_int_setting(
                values, "ROUTERANKER_CTA_TRACKER_VEHICLE_STALE_SECONDS", 120, minimum=1
            ),
            cta_tracker_prediction_stale_seconds=_int_setting(
                values, "ROUTERANKER_CTA_TRACKER_PREDICTION_STALE_SECONDS", 120, minimum=1
            ),
            analytics_cache_ttl_seconds=_int_setting(
                values, "ROUTERANKER_ANALYTICS_CACHE_TTL_SECONDS", 300, minimum=0
            ),
            analytics_cache_max_entries=_int_setting(
                values, "ROUTERANKER_ANALYTICS_CACHE_MAX_ENTRIES", 32, minimum=1
            ),
            analytics_max_routes=_int_setting(
                values, "ROUTERANKER_ANALYTICS_MAX_ROUTES", 50, minimum=1
            ),
            analytics_max_points=_int_setting(
                values, "ROUTERANKER_ANALYTICS_MAX_POINTS", 5000, minimum=1
            ),
            analytics_min_observation_days=_int_setting(
                values, "ROUTERANKER_ANALYTICS_MIN_OBSERVATION_DAYS", 30, minimum=1
            ),
            analytics_sample_limit=_int_setting(
                values, "ROUTERANKER_ANALYTICS_SAMPLE_LIMIT", 20, minimum=1
            ),
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide foundation settings."""
    return Settings.from_environment()


# Legacy compatibility singleton. It is derived from the same validated
# environment-backed settings and performs no directory creation or artifact
# access at import time.
settings = get_settings()
