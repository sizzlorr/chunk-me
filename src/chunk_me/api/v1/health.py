"""Health, readiness, and dependency-free liveness check endpoints."""

import asyncio
import time
from dataclasses import dataclass
from typing import cast

from fastapi import APIRouter, Depends, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from chunk_me.core.config import Settings
from chunk_me.core.database import check_database_health
from chunk_me.core.redis import check_redis_health, get_redis
from chunk_me.core.security import get_app_settings
from chunk_me.schemas.common import DependencyStatus, HealthResponse

router = APIRouter(tags=["health"])


@dataclass(frozen=True, slots=True)
class _HealthCacheEntry:
    """Short-lived cached readiness probe result."""

    response_payload: HealthResponse
    is_healthy: bool
    expires_at: float


def get_db_engine(request: Request) -> AsyncEngine:
    """Retrieve the shared AsyncEngine from FastAPI application state."""
    return cast(AsyncEngine, request.app.state.db_engine)


def _get_health_lock(request: Request) -> asyncio.Lock:
    lock = getattr(request.app.state, "health_cache_lock", None)
    if not isinstance(lock, asyncio.Lock):
        lock = asyncio.Lock()
        request.app.state.health_cache_lock = lock
    return lock


def _read_cached_health(request: Request) -> _HealthCacheEntry | None:
    cached = getattr(request.app.state, "health_cache_entry", None)
    if isinstance(cached, _HealthCacheEntry) and time.monotonic() < cached.expires_at:
        return cached
    return None


@router.get("/livez")
async def liveness_check(
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str]:
    """Return process liveness without querying Postgres or Redis."""
    return {"status": "ok", "version": settings.app_version}


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
async def health_check(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    db_engine: AsyncEngine = Depends(get_db_engine),
    redis_client: Redis = Depends(get_redis),
) -> HealthResponse:
    """Check Postgres and Redis readiness concurrently with optional short TTL caching."""
    ttl_seconds = settings.health_cache_ttl_seconds
    if ttl_seconds > 0.0:
        cached = _read_cached_health(request)
        if cached is not None:
            if not cached.is_healthy:
                response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return cached.response_payload

    lock = _get_health_lock(request)
    async with lock:
        if ttl_seconds > 0.0:
            cached = _read_cached_health(request)
            if cached is not None:
                if not cached.is_healthy:
                    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
                return cached.response_payload

        sanitize_errors = settings.app_env == "production"
        async with asyncio.TaskGroup() as tg:
            db_task = tg.create_task(
                check_database_health(db_engine, sanitize_errors=sanitize_errors)
            )
            redis_task = tg.create_task(
                check_redis_health(redis_client, sanitize_errors=sanitize_errors)
            )

        dependencies: dict[str, DependencyStatus] = {
            "postgres": db_task.result(),
            "redis": redis_task.result(),
        }
        is_healthy = all(dep.status == "ok" for dep in dependencies.values())
        payload = HealthResponse(
            status="ok" if is_healthy else "degraded",
            version=settings.app_version,
            environment=settings.app_env,
            dependencies=dependencies,
        )
        if ttl_seconds > 0.0:
            request.app.state.health_cache_entry = _HealthCacheEntry(
                response_payload=payload,
                is_healthy=is_healthy,
                expires_at=time.monotonic() + ttl_seconds,
            )

    if not is_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return payload
