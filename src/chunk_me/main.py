"""FastAPI application factory, async lifespan, middleware, and CLI entrypoint."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import structlog
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.api.v1.router import api_v1_router
from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.cleanup import SessionCleanupWorker, recover_stale_indexes
from chunk_me.core.config import Settings, get_settings
from chunk_me.core.database import (
    create_checkpoint_pool,
    create_db_engine,
    create_session_factory,
)
from chunk_me.core.logging import configure_logging, get_logger
from chunk_me.core.redis import create_redis_client
from chunk_me.observability import ObservabilityClient
from chunk_me.services.arena import ArenaService
from chunk_me.services.embeddings import GeminiEmbeddingService, OpenRouterEmbeddingService
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.gemini import GeminiProvider
from chunk_me.services.llm.openrouter import OpenRouterProvider
from chunk_me.services.query_generator import QueryGeneratorService
from chunk_me.services.reranker import FlashRankReranker
from chunk_me.services.retrieval import HybridRetrievalService


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize and cleanly dispose async DB, Redis, and LangGraph pools."""
    settings: Settings = app.state.settings
    logger = get_logger(__name__)

    db_engine = create_db_engine(settings)
    db_session_factory = create_session_factory(db_engine)
    redis_client = create_redis_client(settings)
    budget_tracker = DailyBudgetTracker(
        redis_client,
        daily_cap_usd=settings.daily_budget_usd_cap,
    )
    embedding_provider = GeminiEmbeddingService(
        settings,
        redis_client=redis_client,
        budget_tracker=budget_tracker,
    )
    openrouter_embedding_provider = OpenRouterEmbeddingService(
        settings,
        redis_client=redis_client,
        budget_tracker=budget_tracker,
    )
    embedding_providers = {
        "gemini": embedding_provider,
        "openrouter": openrouter_embedding_provider,
    }
    reranker = FlashRankReranker(
        model_name=settings.flashrank_model_name,
        cache_dir=settings.flashrank_cache_dir,
        max_length=settings.flashrank_max_length,
    )
    llm_provider = GeminiProvider(settings)
    openrouter_provider = OpenRouterProvider(settings)
    observability = ObservabilityClient.from_settings(settings)
    if observability.enabled and settings.app_env != "test":
        try:
            await observability.warmup_project_id()
        except Exception as exc:
            logger.warning("langfuse_project_warmup_failed", error=str(exc))
    evaluator = ArenaEvaluator(
        llm_provider=llm_provider,
        providers={"gemini": llm_provider, "openrouter": openrouter_provider},
        judge_model=settings.judge_model,
        timeout_seconds=settings.eval_timeout_seconds,
    )
    indexing_service = IndexingService(
        db_session_factory,
        embedding_provider,
        embedding_providers=embedding_providers,
        batch_size=settings.embedding_batch_size,
    )
    retrieval_service = HybridRetrievalService(
        embedding_provider=embedding_provider,
        embedding_providers=embedding_providers,
        reranker=reranker,
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        min_candidates=settings.retrieval_min_candidates,
        rerank_timeout_seconds=settings.flashrank_timeout_seconds,
    )
    arena_service = ArenaService(
        session_factory=db_session_factory,
        retrieval_service=retrieval_service,
        providers={"gemini": llm_provider, "openrouter": openrouter_provider},
        evaluator=evaluator,
        observability=observability,
        budget_tracker=budget_tracker,
        llm_concurrency=settings.arena_llm_concurrency,
    )

    checkpoint_pool = create_checkpoint_pool(settings)
    await checkpoint_pool.open()
    checkpointer = AsyncPostgresSaver(checkpoint_pool)
    await checkpointer.setup()

    profiler_agent = ProfilerAgent(
        session_factory=db_session_factory,
        indexing_service=indexing_service,
        llm_provider=llm_provider,
        checkpointer=checkpointer,
        observability=observability,
    )
    query_generator = QueryGeneratorService(
        settings=settings,
        gemini_provider=llm_provider,
        openrouter_provider=openrouter_provider,
        redis_client=redis_client,
        observability=observability,
    )

    if settings.flashrank_prewarm and settings.app_env != "test":
        try:
            await reranker.warmup()
        except Exception as exc:
            logger.warning("flashrank_prewarm_failed", error=str(exc))

    try:
        await recover_stale_indexes(db_session_factory, older_than_seconds=0)
    except Exception as exc:
        logger.warning("startup_stale_index_recovery_failed", error=str(exc))

    cleanup_worker: SessionCleanupWorker | None = None
    if settings.session_cleanup_enabled:
        cleanup_worker = SessionCleanupWorker(
            db_session_factory,
            interval_seconds=settings.session_cleanup_interval_seconds,
            stale_index_timeout_seconds=settings.session_cleanup_interval_seconds,
        )
        cleanup_worker.start()

    app.state.db_engine = db_engine
    app.state.db_session_factory = db_session_factory
    app.state.redis_client = redis_client
    app.state.budget_tracker = budget_tracker
    app.state.cleanup_worker = cleanup_worker
    app.state.embedding_provider = embedding_provider
    app.state.embedding_providers = embedding_providers
    app.state.reranker = reranker
    app.state.llm_provider = llm_provider
    app.state.openrouter_provider = openrouter_provider
    app.state.observability = observability
    app.state.evaluator = evaluator
    app.state.indexing_service = indexing_service
    app.state.retrieval_service = retrieval_service
    app.state.arena_service = arena_service
    app.state.checkpoint_pool = checkpoint_pool
    app.state.checkpointer = checkpointer
    app.state.profiler_agent = profiler_agent
    app.state.query_generator = query_generator

    logger.info(
        "chunkme_startup",
        app_env=settings.app_env,
        allow_iframe_embedding=settings.allow_iframe_embedding,
        serve_static=settings.serve_static,
        langfuse_enabled=observability.enabled,
    )
    try:
        yield
    finally:
        if cleanup_worker is not None:
            await cleanup_worker.stop()
        observability.shutdown()
        await openrouter_embedding_provider.aclose()
        await openrouter_provider.aclose()
        await checkpoint_pool.close()
        await redis_client.aclose()
        await db_engine.dispose()
        logger.info("chunkme_shutdown")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the ChunkMe FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings)

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        lifespan=_lifespan,
    )
    application.state.settings = resolved_settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=[
            "X-Request-ID",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Degraded",
        ],
    )

    @application.middleware("http")
    async def request_context_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            if not resolved_settings.allow_iframe_embedding:
                response.headers["X-Frame-Options"] = "DENY"
            rate_limit_headers = getattr(request.state, "rate_limit_headers", None)
            if isinstance(rate_limit_headers, dict):
                for header_name, header_value in rate_limit_headers.items():
                    response.headers[str(header_name)] = str(header_value)
            return response
        finally:
            structlog.contextvars.clear_contextvars()

    application.include_router(api_v1_router)
    _mount_static_spa(application, resolved_settings)
    return application


def _mount_static_spa(application: FastAPI, settings: Settings) -> None:
    """Serve the compiled Vite React SPA and static assets when ``SERVE_STATIC=true``."""
    if not settings.serve_static:
        return

    logger = get_logger(__name__)
    static_root = Path(settings.static_dir).resolve()
    index_html = static_root / "index.html"
    if not index_html.is_file():
        logger.warning("static_spa_dir_missing", static_dir=str(static_root))
        return

    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa-assets")

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        """Serve static files under ``static_dir`` or fall back to ``index.html``."""
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")

        if full_path:
            candidate = (static_root / full_path).resolve()
            if candidate.is_relative_to(static_root) and candidate.is_file():
                return FileResponse(candidate)

        return FileResponse(index_html, headers={"Cache-Control": "no-cache"})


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
