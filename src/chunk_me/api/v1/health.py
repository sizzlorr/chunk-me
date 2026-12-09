"""Health and readiness check endpoints."""

import asyncio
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


def get_db_engine(request: Request) -> AsyncEngine:
    """Retrieve the shared AsyncEngine from FastAPI application state."""
    return cast(AsyncEngine, request.app.state.db_engine)


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
async def health_check(
    response: Response,
    settings: Settings = Depends(get_app_settings),
    db_engine: AsyncEngine = Depends(get_db_engine),
    redis_client: Redis = Depends(get_redis),
) -> HealthResponse:
    """Check Postgres and Redis readiness concurrently."""
    async with asyncio.TaskGroup() as tg:
        db_task = tg.create_task(check_database_health(db_engine))
        redis_task = tg.create_task(check_redis_health(redis_client))

    dependencies: dict[str, DependencyStatus] = {
        "postgres": db_task.result(),
        "redis": redis_task.result(),
    }
    is_healthy = all(dep.status == "ok" for dep in dependencies.values())
    if not is_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if is_healthy else "degraded",
        version=settings.app_version,
        environment=settings.app_env,
        dependencies=dependencies,
    )
