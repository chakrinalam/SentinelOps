"""Main entry point for the SentinelOps FastAPI backend (Phase 1).

This module initializes the FastAPI application, configures CORS for local
frontend development, registers basic exception handlers, and defines the
initial API endpoints.
"""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import List

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.database import (
    DEFAULT_HISTORY_LIMIT,
    MAX_HISTORY_LIMIT,
    DatabaseError,
    HistoricalMetricRecord,
    get_metrics_history,
    init_db,
)
from app.services.collector import MetricsCollector
from app.services.monitoring import (
    MonitoringError,
    SystemMetrics,
    collect_system_metrics,
)

# Load environment variables from a local .env file if present.
load_dotenv()

# ---------------------------------------------------------------------------
# Logging Configuration
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("sentinelops")

# ---------------------------------------------------------------------------
# Application Configuration
# ---------------------------------------------------------------------------
APP_NAME: str = os.getenv("APP_NAME", "SentinelOps")
APP_VERSION: str = os.getenv("APP_VERSION", __version__)
ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")

DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000,"
    "http://localhost:5173,"
    "http://127.0.0.1:3000,"
    "http://127.0.0.1:5173"
)


def get_cors_origins() -> List[str]:
    """Parse allowed CORS origins from the CORS_ORIGINS environment variable."""
    raw_origins = os.getenv("CORS_ORIGINS", DEFAULT_CORS_ORIGINS)
    return [origin.strip() for origin in raw_origins.split(",") if origin.strip()]


# ---------------------------------------------------------------------------
# Response Models
# ---------------------------------------------------------------------------
class RootResponse(BaseModel):
    """Response schema for the root endpoint."""

    project: str = Field(..., examples=["SentinelOps"])
    status: str = Field(..., examples=["running"])
    message: str = Field(..., examples=["SentinelOps API is running."])


class HealthResponse(BaseModel):
    """Response schema for the health check endpoint."""

    status: str = Field(..., examples=["healthy"])
    service: str = Field(..., examples=["SentinelOps Backend"])
    timestamp: str = Field(..., examples=["2026-12-27T05:12:18+00:00"])


class SystemInfoResponse(BaseModel):
    """Response schema for basic application metadata."""

    application: str = Field(..., examples=["SentinelOps"])
    version: str = Field(..., examples=["0.1.0"])
    environment: str = Field(..., examples=["development"])
    phase: str = Field(..., examples=["Phase 1 - Backend Foundation"])
    description: str = Field(
        ...,
        examples=["Initial FastAPI backend foundation for SentinelOps."],
    )


class ErrorResponse(BaseModel):
    """Standardized error response schema."""

    error: str
    detail: str
    status_code: int


# ---------------------------------------------------------------------------
# FastAPI Application Setup
# ---------------------------------------------------------------------------
metrics_collector = MetricsCollector()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite storage and manage the background metrics collector."""
    init_db()
    await metrics_collector.start()
    try:
        yield
    finally:
        await metrics_collector.stop()


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description=(
        "FastAPI backend for SentinelOps. Provides health, system info, "
        "live host monitoring, and historical metrics storage."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# Configure CORS for local React development servers (CRA / Vite).
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Basic Error Handling
# ---------------------------------------------------------------------------
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Return a consistent JSON payload for expected HTTP errors."""
    logger.warning(
        "HTTP %s error on %s %s: %s",
        exc.status_code,
        request.method,
        request.url.path,
        exc.detail,
    )
    payload = ErrorResponse(
        error="HTTP Error",
        detail=str(exc.detail),
        status_code=exc.status_code,
    )
    return JSONResponse(status_code=exc.status_code, content=payload.model_dump())


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Return a consistent JSON payload for request validation failures."""
    logger.warning(
        "Validation error on %s %s: %s",
        request.method,
        request.url.path,
        exc.errors(),
    )
    payload = ErrorResponse(
        error="Validation Error",
        detail="Invalid request parameters or body.",
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=payload.model_dump(),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch unexpected errors without exposing internal tracebacks."""
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    payload = ErrorResponse(
        error="Internal Server Error",
        detail="An unexpected error occurred. Please try again later.",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=payload.model_dump(),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get(
    "/",
    response_model=RootResponse,
    tags=["General"],
    summary="Get API root status",
)
def read_root() -> RootResponse:
    """Return the project name and current API status."""
    return RootResponse(
        project=APP_NAME,
        status="running",
        message=f"{APP_NAME} API is running.",
    )


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["Health"],
    summary="Check backend health",
)
def health_check() -> HealthResponse:
    """Return the health status of the SentinelOps backend service."""
    return HealthResponse(
        status="healthy",
        service=f"{APP_NAME} Backend",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@app.get(
    "/api/v1/system/info",
    response_model=SystemInfoResponse,
    tags=["System"],
    summary="Get application information",
)
def get_system_info() -> SystemInfoResponse:
    """Return basic application metadata, environment, and version."""
    return SystemInfoResponse(
        application=APP_NAME,
        version=APP_VERSION,
        environment=ENVIRONMENT,
        phase="Phase 1 - Backend Foundation",
        description="Initial FastAPI backend foundation for SentinelOps.",
    )


@app.get(
    "/api/v1/monitoring/metrics",
    response_model=SystemMetrics,
    tags=["Monitoring"],
    summary="Get host infrastructure metrics",
)
def get_monitoring_metrics() -> SystemMetrics:
    """Return current CPU, RAM, and disk utilization metrics."""
    try:
        return collect_system_metrics()
    except MonitoringError as exc:
        logger.error("Monitoring metrics collection failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get(
    "/api/v1/monitoring/history",
    response_model=List[HistoricalMetricRecord],
    tags=["Monitoring"],
    summary="Get historical infrastructure metrics",
)
def get_monitoring_history(
    limit: int = Query(
        default=DEFAULT_HISTORY_LIMIT,
        ge=1,
        le=MAX_HISTORY_LIMIT,
        description="Maximum number of latest metric records to return (1-1000).",
    ),
) -> List[HistoricalMetricRecord]:
    """Return stored historical metrics in chronological order (oldest first)."""
    try:
        return get_metrics_history(limit=limit)
    except DatabaseError as exc:
        logger.error("Failed to fetch historical metrics: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
