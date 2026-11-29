<<<<<<< HEAD
"""FastAPI application factory for RouteRanker v1."""
=======
"""RouteRanker FastAPI Backend Application.

Initializes the application, configures CORS, mounts API routers,
and executes the GTFS data preprocessing pipeline and ML model training on startup.
"""
>>>>>>> origin/kishore

from __future__ import annotations

import logging
<<<<<<< HEAD
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api.v1.health import router as health_router
from .api.v1.router import api_v1_router
from .core.config import Settings, get_settings

logger = logging.getLogger(__name__)

API_DESCRIPTION = (
    "Backend API for the RouteRanker dashboard: frozen CTA ridership "
    "network and route analytics, live CTA Bus Tracker evidence, historical "
    "replay, EDA insights, scenario and optimisation diagnostics, frozen "
    "p2_rf_demand model forecasts and model performance, data coverage, "
    "and pipeline architecture."
)


def _error_code_for_status(status_code: int) -> str:
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        405: "method_not_allowed",
        422: "validation_error",
        429: "rate_limited",
        502: "upstream_error",
        503: "service_unavailable",
        504: "upstream_timeout",
    }.get(status_code, "http_error")


async def _request_validation_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = [
        {
            "loc": list(error.get("loc", ())),
            "msg": error.get("msg", "Invalid value"),
            "type": error.get("type", "value_error"),
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"detail": errors, "code": "validation_error"},
    )


async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    detail: Any = exc.detail
    code = _error_code_for_status(exc.status_code)
    if isinstance(detail, dict) and isinstance(detail.get("code"), str):
        code = detail["code"]
        detail = detail.get("message", "The request was rejected by the backend.")
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": detail, "code": code},
    )


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled API error")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "code": "internal_error"},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI app with separated initialization and routing."""
    settings = settings or get_settings()

    app = FastAPI(
        title="RouteRanker API",
        description=API_DESCRIPTION,
        version=settings.version,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    app.state.settings = settings

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["*"],
        )

    app.include_router(health_router)
    app.include_router(api_v1_router)

    app.add_exception_handler(RequestValidationError, _request_validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)

    return app


app = create_app()
=======
import sys
from pathlib import Path

# Add backend directory to path if executed directly
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.api.compat import FastAPI, CORSMiddleware, HAS_FASTAPI
from app.api.analytics import router as analytics_router
from app.api.coverage import router as coverage_router
from app.api.dashboard import router as dashboard_router
from app.api.data import router as data_router
from app.api.health import router as health_router
from app.api.insights import router as insights_router
from app.api.ml import router as ml_router
from app.api.optimization import router as optimization_router
from app.api.overlap import router as overlap_router
from app.api.routes import router as routes_router
from app.core.config import settings
from app.core.database import db
from data_processing.feature_engineering import RouteFeatureEngineer
from data_processing.preprocessing import GTFSPreprocessor
from ml.clustering import RouteClusteringPipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("routeranker")


def create_app() -> FastAPI:
    """Factory function to build and configure the RouteRanker application."""
    application = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description="High-performance GTFS analytical engine, route clustering, and schedule scenario simulation API.",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )

    # Configure CORS
    if HAS_FASTAPI:
        from fastapi.middleware.cors import CORSMiddleware as RealCORSMiddleware
        application.add_middleware(
            RealCORSMiddleware,
            allow_origins=settings.CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # Startup event: execute pipeline if data not ready
    @application.on_event("startup")
    def startup_event() -> None:
        logger.info("Initializing RouteRanker Backend Application...")
        settings.ensure_directories()

        if not db.is_data_ready():
            logger.info("Processed data not detected. Executing GTFS preprocessing pipeline...")
            preprocessor = GTFSPreprocessor()
            prep_result = preprocessor.run_pipeline()
            logger.info(f"Preprocessing completed: {prep_result.get('elapsed_seconds')}s, Quality Score={prep_result.get('quality_score')}%")

            logger.info("Computing schedule-derived route features...")
            engineer = RouteFeatureEngineer()
            engineer.build_features()
            logger.info("Route features successfully engineered.")

        # Train baseline clustering models if not already saved
        kmeans_path = settings.DATA_MODELS_DIR / "kmeans_model.joblib"
        if not kmeans_path.exists():
            logger.info("Training initial ML clustering models...")
            features_df = db.get_table("route_features")
            pipeline = RouteClusteringPipeline()
            pipeline.fit_kmeans(features_df, n_clusters=4)
            pipeline.fit_dbscan(features_df, eps=1.2, min_samples=5)
            logger.info("Initial ML models saved to data/models/")

        # Initialize analytical database views
        if db.is_duckdb_available():
            db.get_duckdb_conn()
            logger.info("DuckDB analytical database views active.")

        logger.info("RouteRanker Backend initialization complete. API is ready.")

    # Mount API routers
    application.include_router(health_router, prefix=settings.API_V1_PREFIX)
    application.include_router(dashboard_router, prefix=settings.API_V1_PREFIX)
    application.include_router(routes_router, prefix=settings.API_V1_PREFIX)
    application.include_router(coverage_router, prefix=settings.API_V1_PREFIX)
    application.include_router(overlap_router, prefix=settings.API_V1_PREFIX)
    application.include_router(analytics_router, prefix=settings.API_V1_PREFIX)
    application.include_router(ml_router, prefix=settings.API_V1_PREFIX)
    application.include_router(optimization_router, prefix=settings.API_V1_PREFIX)
    application.include_router(data_router, prefix=settings.API_V1_PREFIX)
    application.include_router(insights_router, prefix=settings.API_V1_PREFIX)

    @application.get("/")
    def root() -> dict:
        return {
            "name": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "docs": "/api/docs",
            "health": "/api/health",
        }

    return application


app = create_app()


if __name__ == "__main__":
    try:
        import uvicorn
        uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
    except ImportError:
        logger.warning("Uvicorn not found. Running standalone pipeline verification...")
        preprocessor = GTFSPreprocessor()
        preprocessor.run_pipeline()
        engineer = RouteFeatureEngineer()
        engineer.build_features()
        print("Pipeline verified successfully.")

>>>>>>> origin/kishore
