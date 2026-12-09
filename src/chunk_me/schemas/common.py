"""Shared healthcheck and error response schemas."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class DependencyStatus(BaseModel):
    """Health status and latency for an infrastructure dependency."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "error"]
    latency_ms: float | None = None
    detail: str | None = None


class HealthResponse(BaseModel):
    """Readiness payload returned by ``GET /api/v1/health``."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok", "degraded"]
    version: str
    environment: str
    dependencies: dict[str, DependencyStatus]


class ErrorResponse(BaseModel):
    """Consistent JSON error payload for HTTP error responses."""

    model_config = ConfigDict(frozen=True)

    detail: str
    request_id: str | None = None
