"""FastAPI application factory, async lifespan, middleware, and CLI entrypoint."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

import structlog
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.api.v1.router import api_v1_router
from chunk_me.core.config import Settings, get_settings
from chunk_me.core.database import create_db_engine, create_session_factory
from chunk_me.core.logging import configure_logging, get_logger
from chunk_me.core.redis import create_redis_client
from chunk_me.services.arena import ArenaService
from chunk_me.services.embeddings import GeminiEmbeddingService
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.gemini import GeminiProvider
from chunk_me.services.llm.openrouter import OpenRouterProvider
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
    embedding_provider = GeminiEmbeddingService(settings, redis_client=redis_client)
    reranker = FlashRankReranker(
        model_name=settings.flashrank_model_name,
        cache_dir=settings.flashrank_cache_dir,
        max_length=settings.flashrank_max_length,
    )
    llm_provider = GeminiProvider(settings)
    openrouter_provider = OpenRouterProvider(settings)
    indexing_service = IndexingService(
        db_session_factory,
        embedding_provider,
        batch_size=settings.embedding_batch_size,
    )
    retrieval_service = HybridRetrievalService(
        embedding_provider=embedding_provider,
        reranker=reranker,
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        min_candidates=settings.retrieval_min_candidates,
    )
    arena_service = ArenaService(
        session_factory=db_session_factory,
        retrieval_service=retrieval_service,
        providers={"gemini": llm_provider, "openrouter": openrouter_provider},
        llm_concurrency=settings.arena_llm_concurrency,
    )

    checkpoint_pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
        conninfo=settings.checkpoint_database_url,
        connection_class=AsyncConnection[DictRow],
        min_size=1,
        max_size=5,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    await checkpoint_pool.open()
    checkpointer = AsyncPostgresSaver(checkpoint_pool)
    await checkpointer.setup()

    profiler_agent = ProfilerAgent(
        session_factory=db_session_factory,
        indexing_service=indexing_service,
        llm_provider=llm_provider,
        checkpointer=checkpointer,
    )

    app.state.db_engine = db_engine
    app.state.db_session_factory = db_session_factory
    app.state.redis_client = redis_client
    app.state.embedding_provider = embedding_provider
    app.state.reranker = reranker
    app.state.llm_provider = llm_provider
    app.state.openrouter_provider = openrouter_provider
    app.state.indexing_service = indexing_service
    app.state.retrieval_service = retrieval_service
    app.state.arena_service = arena_service
    app.state.checkpoint_pool = checkpoint_pool
    app.state.checkpointer = checkpointer
    app.state.profiler_agent = profiler_agent

    logger.info(
        "chunkme_startup",
        app_env=settings.app_env,
        allow_iframe_embedding=settings.allow_iframe_embedding,
    )
    try:
        yield
    finally:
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
        expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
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
    return application


app = create_app()


def run() -> None:
    """Launch the Uvicorn server using configured host and port settings."""
    settings = get_settings()
    uvicorn.run(
        "chunk_me.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.app_env == "development",
    )
