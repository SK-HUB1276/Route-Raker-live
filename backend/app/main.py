"""FastAPI application factory for RouteRanker v1."""

from __future__ import annotations

import logging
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
