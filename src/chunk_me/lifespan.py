"""Async FastAPI lifespan wiring DB, Redis, LangGraph checkpointer, and AI services."""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.cleanup import SessionCleanupWorker, recover_stale_indexes
from chunk_me.core.config import Settings
from chunk_me.core.database import (
    create_checkpoint_pool,
    create_db_engine,
    create_session_factory,
)
from chunk_me.core.logging import get_logger
from chunk_me.core.redis import create_redis_client
from chunk_me.observability import ObservabilityClient
from chunk_me.services.arena import ArenaService
from chunk_me.services.embeddings import GeminiEmbeddingService, OpenRouterEmbeddingService
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.base import VisionLLMProvider
from chunk_me.services.llm.gemini import GeminiProvider
from chunk_me.services.llm.openrouter import OpenRouterProvider
from chunk_me.services.projection import VectorProjectionService
from chunk_me.services.query_generator import QueryGeneratorService
from chunk_me.services.reranker import LLMListwiseReranker, RerankerRegistry
from chunk_me.services.retrieval import HybridRetrievalService
from chunk_me.services.vision_captioner import VisionCaptioner


class LazyCheckpointerInitializer:
    """Defer LangGraph Postgres pool opening & DDL setup until the first Profiler call."""

    def __init__(
        self,
        pool: AsyncConnectionPool[AsyncConnection[DictRow]],
        checkpointer: AsyncPostgresSaver,
    ) -> None:
        self._pool = pool
        self._checkpointer = checkpointer
        self._lock = asyncio.Lock()
        self._opened = False
        self._ready = False

    def _is_ready(self) -> bool:
        return self._ready

    async def ensure_ready(self) -> None:
        """Open the checkpoint pool and verify LangGraph tables once on demand."""
        if self._is_ready():
            return
        async with self._lock:
            if self._is_ready():
                return
            if not self._opened:
                await self._pool.open()
                self._opened = True
            await self._checkpointer.setup()
            self._ready = True

    async def aclose(self) -> None:
        """Close the checkpoint pool only if it was opened."""
        async with self._lock:
            if not self._opened:
                return
            await self._pool.close()
            self._opened = False
            self._ready = False


async def run_startup_task(
    name: str,
    coro: Awaitable[object],
    logger: structlog.stdlib.BoundLogger,
) -> None:
    """Execute a non-blocking startup warmup/maintenance task with warning logging."""
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning(name, error=str(exc))


@asynccontextmanager
async def app_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize and cleanly dispose async DB, Redis, and LangGraph pools."""
    settings: Settings = app.state.settings
    logger = get_logger(__name__)

    db_engine = create_db_engine(settings)
    db_session_factory = create_session_factory(db_engine)
    redis_client = create_redis_client(settings)
    budget_tracker = DailyBudgetTracker(
        redis_client,
        daily_cap_usd=settings.daily_budget_usd_cap,
        fail_closed=settings.app_env == "production",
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
    llm_provider = GeminiProvider(settings)
    openrouter_provider = OpenRouterProvider(settings)
    observability = ObservabilityClient.from_settings(settings)
    llm_reranker = LLMListwiseReranker(
        providers={"gemini": llm_provider, "openrouter": openrouter_provider},
        model_id=settings.llm_reranker_model,
        budget_tracker=budget_tracker,
        observability=observability,
        max_candidate_tokens=settings.llm_reranker_max_candidate_tokens,
        concurrency=settings.llm_reranker_concurrency,
        timeout_seconds=settings.llm_reranker_timeout_seconds,
    )
    reranker_registry = RerankerRegistry(
        default_model=settings.flashrank_model_name,
        cache_dir=settings.flashrank_cache_dir,
        max_length=settings.flashrank_max_length,
        max_loaded_models=settings.flashrank_max_loaded_models,
        llm_reranker=llm_reranker,
    )
    evaluator = ArenaEvaluator(
        llm_provider=llm_provider,
        providers={"gemini": llm_provider, "openrouter": openrouter_provider},
        judge_model=settings.judge_model,
        timeout_seconds=settings.eval_timeout_seconds,
    )
    vision_providers: dict[str, VisionLLMProvider] = {}
    if settings.gemini_api_key is not None and settings.gemini_api_key.get_secret_value().strip():
        vision_providers["gemini"] = llm_provider
    if (
        settings.openrouter_api_key is not None
        and settings.openrouter_api_key.get_secret_value().strip()
    ):
        vision_providers["openrouter"] = openrouter_provider
    vision_captioner = VisionCaptioner(
        providers=vision_providers,
        primary_model=settings.vision_primary_model,
        fallback_model=settings.vision_fallback_model,
        redis_client=redis_client,
        budget_tracker=budget_tracker,
        observability=observability,
        concurrency=settings.vision_concurrency,
        timeout_seconds=settings.vision_timeout_seconds,
        cache_ttl_seconds=settings.vision_cache_ttl_seconds,
    )
    indexing_service = IndexingService(
        db_session_factory,
        embedding_provider,
        embedding_providers=embedding_providers,
        vision_captioner=vision_captioner,
        batch_size=settings.embedding_batch_size,
    )
    retrieval_service = HybridRetrievalService(
        embedding_provider=embedding_provider,
        embedding_providers=embedding_providers,
        reranker=None,
        reranker_registry=reranker_registry,
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        min_candidates=settings.retrieval_min_candidates,
        rerank_pool_multiplier=settings.retrieval_rerank_pool_multiplier,
        min_rerank_pool=settings.retrieval_min_rerank_pool,
        rerank_timeout_seconds=settings.flashrank_timeout_seconds,
    )
    projection_service = VectorProjectionService(
        embedding_provider=embedding_provider,
        embedding_providers=embedding_providers,
        redis_client=redis_client,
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
    checkpointer = AsyncPostgresSaver(checkpoint_pool)
    checkpointer_initializer = LazyCheckpointerInitializer(checkpoint_pool, checkpointer)

    profiler_agent = ProfilerAgent(
        session_factory=db_session_factory,
        indexing_service=indexing_service,
        llm_provider=llm_provider,
        checkpointer=checkpointer,
        observability=observability,
        budget_tracker=budget_tracker,
        ensure_ready=checkpointer_initializer.ensure_ready,
    )
    query_generator = QueryGeneratorService(
        settings=settings,
        gemini_provider=llm_provider,
        openrouter_provider=openrouter_provider,
        redis_client=redis_client,
        observability=observability,
        budget_tracker=budget_tracker,
    )

    startup_tasks: list[asyncio.Task[None]] = []
    if settings.app_env != "test":
        if observability.enabled:
            startup_tasks.append(
                asyncio.create_task(
                    run_startup_task(
                        "langfuse_project_warmup_failed",
                        observability.warmup_project_id(),
                        logger,
                    ),
                    name="startup-langfuse-warmup",
                )
            )
        if settings.flashrank_prewarm:
            startup_tasks.append(
                asyncio.create_task(
                    run_startup_task(
                        "flashrank_prewarm_failed",
                        reranker_registry.warmup(),
                        logger,
                    ),
                    name="startup-flashrank-prewarm",
                )
            )
        startup_tasks.append(
            asyncio.create_task(
                run_startup_task(
                    "startup_stale_index_recovery_failed",
                    recover_stale_indexes(db_session_factory, older_than_seconds=0),
                    logger,
                ),
                name="startup-stale-index-recovery",
            )
        )

    cleanup_worker: SessionCleanupWorker | None = None
    if settings.session_cleanup_enabled:
        cleanup_worker = SessionCleanupWorker(
            db_session_factory,
            interval_seconds=settings.session_cleanup_interval_seconds,
            stale_index_timeout_seconds=settings.session_cleanup_interval_seconds,
            demo_run_ttl_hours=settings.session_document_ttl_hours,
            private_report_ttl_days=settings.private_report_ttl_days,
            purge_checkpoints=True,
        )
        cleanup_worker.start()

    if (
        settings.app_env == "production"
        and not settings.public_base_url
        and not settings.allowed_public_hosts
    ):
        logger.warning(
            "production_public_origin_unpinned",
            message=(
                "Neither PUBLIC_BASE_URL nor ALLOWED_PUBLIC_HOSTS is set; "
                "public origin for /robots.txt, /sitemap.xml, and SEO tags relies on Host headers."
            ),
        )

    app.state.db_engine = db_engine
    app.state.db_session_factory = db_session_factory
    app.state.redis_client = redis_client
    app.state.budget_tracker = budget_tracker
    app.state.cleanup_worker = cleanup_worker
    app.state.embedding_provider = embedding_provider
    app.state.embedding_providers = embedding_providers
    app.state.reranker = None
    app.state.reranker_registry = reranker_registry
    app.state.llm_provider = llm_provider
    app.state.openrouter_provider = openrouter_provider
    app.state.observability = observability
    app.state.evaluator = evaluator
    app.state.vision_captioner = vision_captioner
    app.state.indexing_service = indexing_service
    app.state.retrieval_service = retrieval_service
    app.state.projection_service = projection_service
    app.state.arena_service = arena_service
    app.state.checkpoint_pool = checkpoint_pool
    app.state.checkpointer = checkpointer
    app.state.checkpointer_initializer = checkpointer_initializer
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
        for task in startup_tasks:
            if not task.done():
                task.cancel()
        for task in startup_tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if cleanup_worker is not None:
            await cleanup_worker.stop()
        observability.shutdown()
        await openrouter_embedding_provider.aclose()
        await openrouter_provider.aclose()
        await checkpointer_initializer.aclose()
        await redis_client.aclose()
        await db_engine.dispose()
        logger.info("chunkme_shutdown")
