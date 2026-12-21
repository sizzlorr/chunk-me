"""FastAPI application factory, lazy ASGI entrypoint, and CLI runner."""

import uvicorn
from fastapi import FastAPI

from chunk_me.api.v1.router import build_api_v1_router
from chunk_me.core.config import Settings, get_settings
from chunk_me.core.lifespan import (
    LazyCheckpointerInitializer as _LazyCheckpointerInitializer,
)
from chunk_me.core.lifespan import app_lifespan
from chunk_me.core.logging import configure_logging
from chunk_me.core.middleware import register_middlewares
from chunk_me.core.spa import mount_static_spa

__all__ = [
    "_LazyCheckpointerInitializer",
    "create_app",
    "run",
]


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the ChunkMe FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings)

    is_prod = resolved_settings.app_env == "production"
    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        lifespan=app_lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )
    application.state.settings = resolved_settings
    register_middlewares(application, resolved_settings)

    @application.get("/livez", include_in_schema=False)
    async def root_liveness() -> dict[str, str]:
        """Return process liveness without querying Postgres or Redis."""
        return {"status": "ok", "version": resolved_settings.app_version}

    application.include_router(build_api_v1_router(include_demo_routes=not is_prod))
    mount_static_spa(application, resolved_settings)
    return application


def __getattr__(name: str) -> FastAPI:
    """Lazily build the ASGI app on ``chunk_me.main:app`` lookup without import side effects."""
    if name == "app":
        return create_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def run() -> None:
    """Launch the Uvicorn server using configured host and port settings."""
    settings = get_settings()
    uvicorn.run(
        "chunk_me.main:create_app",
        host=settings.host,
        port=settings.port,
        reload=settings.app_env == "development",
        factory=True,
    )
