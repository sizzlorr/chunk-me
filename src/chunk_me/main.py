"""FastAPI application factory, async lifespan, middleware, and CLI entrypoint."""

import asyncio
import contextlib
import html
import json
import re
import urllib.parse
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import structlog
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.api.v1.router import build_api_v1_router
from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.cleanup import SessionCleanupWorker, recover_stale_indexes
from chunk_me.core.config import Settings, get_settings
from chunk_me.core.database import (
    create_checkpoint_pool,
    create_db_engine,
    create_session_factory,
)
from chunk_me.core.logging import configure_logging, get_logger
from chunk_me.core.rate_limit import is_trusted_proxy
from chunk_me.core.redis import create_redis_client
from chunk_me.observability import ObservabilityClient
from chunk_me.schemas.results import (
    MAX_EXPERIMENT_META_BYTES,
    MAX_REPORT_PAYLOAD_BYTES,
    SLUG_PATTERN,
)
from chunk_me.services.arena import ArenaService
from chunk_me.services.embeddings import GeminiEmbeddingService, OpenRouterEmbeddingService
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.gemini import GeminiProvider
from chunk_me.services.llm.openrouter import OpenRouterProvider
from chunk_me.services.query_generator import QueryGeneratorService
from chunk_me.services.reranker import LLMListwiseReranker, RerankerRegistry
from chunk_me.services.retrieval import HybridRetrievalService


class _LazyCheckpointerInitializer:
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


class _ImmutableAssetsStaticFiles(StaticFiles):
    """Serve Vite content-hashed assets under ``/assets`` with long-lived caching."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200 and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


async def _run_startup_task(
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
    indexing_service = IndexingService(
        db_session_factory,
        embedding_provider,
        embedding_providers=embedding_providers,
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
    checkpointer_initializer = _LazyCheckpointerInitializer(checkpoint_pool, checkpointer)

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
                    _run_startup_task(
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
                    _run_startup_task(
                        "flashrank_prewarm_failed",
                        reranker_registry.warmup(),
                        logger,
                    ),
                    name="startup-flashrank-prewarm",
                )
            )
        startup_tasks.append(
            asyncio.create_task(
                _run_startup_task(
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
    app.state.indexing_service = indexing_service
    app.state.retrieval_service = retrieval_service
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


def _build_csp_header(settings: Settings) -> str:
    """Build Content-Security-Policy respecting ``allow_iframe_embedding``."""
    directives = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    if not settings.allow_iframe_embedding:
        return f"{directives}; frame-ancestors 'none'"
    return directives


def _apply_security_headers(
    response: Response,
    settings: Settings,
    request_id: str,
    path: str,
) -> None:
    """Attach standard HTTP security, iframe, and transport headers."""
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    )
    if not (settings.app_env != "production" and path in {"/docs", "/redoc"}):
        response.headers["Content-Security-Policy"] = _build_csp_header(settings)
    if not settings.allow_iframe_embedding:
        response.headers["X-Frame-Options"] = "DENY"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"


_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


def _resolve_request_id(raw: str | None) -> str:
    """Accept bounded alphanumeric/token ``X-Request-ID`` headers or mint a fresh UUID."""
    if raw:
        candidate = raw.strip()
        if _SAFE_REQUEST_ID_RE.match(candidate):
            return candidate
    return uuid4().hex


class _PostBodyLimitMiddleware:
    """Pure ASGI middleware enforcing POST body size limits on Content-Length & chunked streams."""

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self._settings = settings

    @staticmethod
    def _rule_for_request(path: str, settings: Settings) -> tuple[int, str] | None:
        limits: dict[str, tuple[int, str]] = {
            "/api/v1/documents/upload": (
                settings.max_upload_bytes + 1_048_576,
                (
                    "Request body exceeds maximum allowed limit "
                    f"({settings.max_upload_bytes} bytes)."
                ),
            ),
            "/api/v1/results": (
                MAX_REPORT_PAYLOAD_BYTES + MAX_EXPERIMENT_META_BYTES,
                "Benchmark report payload exceeds the 10 MiB limit.",
            ),
        }
        return limits.get(path)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        app_obj = scope.get("app")
        state_settings = getattr(getattr(app_obj, "state", None), "settings", None)
        active_settings = state_settings if isinstance(state_settings, Settings) else self._settings
        rule = self._rule_for_request(str(scope.get("path", "")), active_settings)
        if rule is None:
            await self.app(scope, receive, send)
            return

        max_bytes, detail = rule
        raw_content_length: bytes | None = None
        for header_name, header_value in scope.get("headers", ()):
            if header_name.lower() == b"content-length":
                raw_content_length = header_value
                break

        if raw_content_length is not None:
            try:
                content_length = int(raw_content_length.decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                content_length = -1
            if content_length > max_bytes:
                early = JSONResponse(status_code=413, content={"detail": detail})
                await early(scope, receive, send)
                return

        total_bytes = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal total_bytes
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body", b"")
                if isinstance(body, (bytes, bytearray)):
                    total_bytes += len(body)
                    if total_bytes > max_bytes:
                        # Raise HTTPException so FastAPI's body parser re-raises it instead of
                        # wrapping a generic Exception into HTTP 400.
                        raise HTTPException(status_code=413, detail=detail)
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except HTTPException as exc:
            if not response_started:
                too_large = JSONResponse(
                    status_code=exc.status_code,
                    content={"detail": exc.detail},
                )
                await too_large(scope, receive, send)
            else:
                raise


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the ChunkMe FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings)

    is_prod = resolved_settings.app_env == "production"
    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        lifespan=_lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )
    application.state.settings = resolved_settings

    application.add_middleware(_PostBodyLimitMiddleware, settings=resolved_settings)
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
    application.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=6)

    @application.middleware("http")
    async def request_context_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = _resolve_request_id(request.headers.get("X-Request-ID"))
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )
        try:
            response = await call_next(request)
            _apply_security_headers(
                response,
                resolved_settings,
                request_id,
                request.url.path,
            )
            rate_limit_headers = getattr(request.state, "rate_limit_headers", None)
            if isinstance(rate_limit_headers, dict):
                for header_name, header_value in rate_limit_headers.items():
                    response.headers[str(header_name)] = str(header_value)
            return response
        finally:
            structlog.contextvars.clear_contextvars()

    @application.get("/livez", include_in_schema=False)
    async def root_liveness() -> dict[str, str]:
        """Return process liveness without querying Postgres or Redis."""
        return {"status": "ok", "version": resolved_settings.app_version}

    application.include_router(build_api_v1_router(include_demo_routes=not is_prod))
    _mount_static_spa(application, resolved_settings)
    return application


_SEO_META_START = "<!-- SEO_META_START -->"
_SEO_META_END = "<!-- SEO_META_END -->"
_SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9.\-:\[\]]+$")


def _extract_host_without_port(host: str) -> str:
    lowered = host.lower()
    if lowered.startswith("["):
        end_bracket = lowered.find("]")
        if end_bracket != -1:
            return lowered[: end_bracket + 1]
    if ":" in lowered:
        return lowered.rsplit(":", 1)[0]
    return lowered


def _resolve_public_origin(request: Request, settings: Settings) -> str:
    """Resolve the public ``scheme://host`` origin safely using config and trusted proxies."""
    if settings.public_base_url:
        return settings.public_base_url

    peer_host = request.client.host if (request.client is not None and request.client.host) else ""
    from_trusted_proxy = is_trusted_proxy(peer_host, settings.trusted_proxy_cidrs)

    if from_trusted_proxy:
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        scheme = forwarded_proto if forwarded_proto in {"http", "https"} else request.url.scheme
        forwarded_host = request.headers.get("x-forwarded-host", "").split(",")[0].strip()
        raw_host = forwarded_host or request.headers.get("host", "").strip() or request.url.netloc
    else:
        scheme = request.url.scheme
        raw_host = request.headers.get("host", "").strip() or request.url.netloc

    fallback_host = settings.allowed_public_hosts[0] if settings.allowed_public_hosts else ""
    clean_host = (
        raw_host if _SAFE_HOST_RE.match(raw_host) else (fallback_host or request.url.netloc)
    )

    if settings.allowed_public_hosts:
        allowed = set(settings.allowed_public_hosts)
        host_lower = clean_host.lower()
        host_only = _extract_host_without_port(clean_host)
        if host_lower not in allowed and host_only not in allowed:
            clean_host = settings.allowed_public_hosts[0]

    return f"{scheme}://{clean_host}".rstrip("/")


def _render_seo_meta_block(path: str, origin: str) -> str:
    """Render route-specific canonical, Open Graph, Twitter, and JSON-LD tags."""
    clean_path = "/" + path.strip("/")
    if clean_path == "/results":
        title = "RAG Chunking Strategy Benchmark Results — ChunkMe"
        description = (
            "Interactive head-to-head RAG chunking benchmark across 6 strategies and 30 queries "
            "comparing faithfulness, answer relevancy, latency, and cost."
        )
        og_type = "article"
        canonical_url = f"{origin}/results"
        image_url = f"{origin}/og-results.png"
        image_alt = "ChunkMe Controlled RAG Chunking Strategy Benchmark Results"
        ld_payload: dict[str, str] = {
            "@context": "https://schema.org",
            "@type": "TechArticle",
            "headline": title,
            "description": description,
            "url": canonical_url,
            "image": image_url,
        }
    elif clean_path.startswith("/results/"):
        report_ref = clean_path.removeprefix("/results/").strip("/")
        safe_ref = urllib.parse.quote(report_ref, safe="-_")
        title = (
            f"Benchmark Report: {report_ref} — ChunkMe"
            if SLUG_PATTERN.match(report_ref)
            else "Benchmark Report — ChunkMe"
        )
        description = (
            "Persisted ChunkMe RAG benchmark report with stage latency, cost Pareto, "
            "failure taxonomy, and retrieved chunk / near-miss drill-down."
        )
        og_type = "article"
        canonical_url = f"{origin}/results/{safe_ref}"
        image_url = f"{origin}/og-results.png"
        image_alt = "ChunkMe Persisted RAG Benchmark Report"
        ld_payload = {
            "@context": "https://schema.org",
            "@type": "TechArticle",
            "headline": title,
            "description": description,
            "url": canonical_url,
            "image": image_url,
        }
    else:
        title = "ChunkMe — Adaptive RAG & Model Arena Workbench"
        description = (
            "Side-by-side RAG experimentation workbench comparing chunking strategies, "
            "pgvector + BM25 hybrid retrieval, FlashRank reranking, and LLM-as-a-Judge evaluation."
        )
        og_type = "website"
        canonical_url = f"{origin}/"
        image_url = f"{origin}/og-image.png"
        image_alt = "ChunkMe Adaptive RAG & Model Arena Workbench"
        ld_payload = {
            "@context": "https://schema.org",
            "@type": "SoftwareApplication",
            "name": "ChunkMe",
            "applicationCategory": "DeveloperApplication",
            "operatingSystem": "Web",
            "description": description,
            "url": canonical_url,
            "image": image_url,
        }

    esc_title = html.escape(title, quote=True)
    esc_desc = html.escape(description, quote=True)
    esc_url = html.escape(canonical_url, quote=True)
    esc_img = html.escape(image_url, quote=True)
    esc_alt = html.escape(image_alt, quote=True)
    json_ld = json.dumps(ld_payload, indent=2).replace("</", "<\\/")

    tags = [
        _SEO_META_START,
        f"<title>{esc_title}</title>",
        f'<meta name="description" content="{esc_desc}" />',
        f'<link rel="canonical" href="{esc_url}" />',
        f'<meta property="og:type" content="{og_type}" />',
        '<meta property="og:site_name" content="ChunkMe" />',
        f'<meta property="og:title" content="{esc_title}" />',
        f'<meta property="og:description" content="{esc_desc}" />',
        f'<meta property="og:url" content="{esc_url}" />',
        f'<meta property="og:image" content="{esc_img}" />',
        '<meta property="og:image:width" content="1200" />',
        '<meta property="og:image:height" content="630" />',
        f'<meta property="og:image:alt" content="{esc_alt}" />',
        '<meta name="twitter:card" content="summary_large_image" />',
        f'<meta name="twitter:title" content="{esc_title}" />',
        f'<meta name="twitter:description" content="{esc_desc}" />',
        f'<meta name="twitter:image" content="{esc_img}" />',
        f'<meta name="twitter:image:alt" content="{esc_alt}" />',
        f'<script type="application/ld+json">\n{json_ld}\n    </script>',
    ]
    if clean_path == "/results":
        tags.append(
            '<link rel="preload" href="/data/results.json" as="fetch" crossorigin="anonymous" />'
        )
    tags.append(_SEO_META_END)
    return "\n    ".join(tags)


def _inject_route_seo(index_template: str, path: str, origin: str) -> str | None:
    """Replace the SEO marker slice in ``index.html`` for the requested route."""
    start = index_template.find(_SEO_META_START)
    end = index_template.find(_SEO_META_END)
    if start == -1 or end == -1 or start >= end:
        return None
    end_exclusive = end + len(_SEO_META_END)
    return (
        index_template[:start]
        + _render_seo_meta_block(path, origin)
        + index_template[end_exclusive:]
    )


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

    index_template = index_html.read_text(encoding="utf-8")

    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        application.mount(
            "/assets",
            _ImmutableAssetsStaticFiles(directory=str(assets_dir)),
            name="spa-assets",
        )

    @application.get("/robots.txt", include_in_schema=False)
    async def robots_txt(request: Request) -> PlainTextResponse:
        """Serve crawler directives pointing to the dynamic sitemap URL."""
        origin = _resolve_public_origin(request, settings)
        body = f"User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {origin}/sitemap.xml\n"
        return PlainTextResponse(body)

    @application.get("/sitemap.xml", include_in_schema=False)
    async def sitemap_xml(request: Request) -> Response:
        """Serve XML sitemap for public ChunkMe entrypoints."""
        origin = html.escape(_resolve_public_origin(request, settings), quote=True)
        xml_body = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            "  <url>\n"
            f"    <loc>{origin}/</loc>\n"
            "    <changefreq>weekly</changefreq>\n"
            "    <priority>0.8</priority>\n"
            "  </url>\n"
            "  <url>\n"
            f"    <loc>{origin}/results</loc>\n"
            "    <changefreq>weekly</changefreq>\n"
            "    <priority>1.0</priority>\n"
            "  </url>\n"
            "</urlset>\n"
        )
        return Response(content=xml_body, media_type="application/xml; charset=utf-8")

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str, request: Request) -> Response:
        """Serve static files under ``static_dir`` or fall back to ``index.html``."""
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")

        if full_path:
            candidate = (static_root / full_path).resolve()
            if candidate.is_relative_to(static_root) and candidate.is_file():
                return FileResponse(candidate, headers={"Cache-Control": "public, max-age=300"})

        rendered = _inject_route_seo(
            index_template, full_path, _resolve_public_origin(request, settings)
        )
        if rendered is not None:
            return HTMLResponse(content=rendered, headers={"Cache-Control": "no-cache"})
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
