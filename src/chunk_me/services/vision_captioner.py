"""Lazy DB/Redis SHA-256 cached multimodal Vision captioner for PDF figures."""

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from redis.asyncio import Redis

from chunk_me.core.budget import BudgetReservation, DailyBudgetTracker
from chunk_me.core.logging import get_logger
from chunk_me.core.prompt_safety import UNTRUSTED_CONTEXT_RULE, wrap_untrusted_context
from chunk_me.core.sanitization import sanitize_fallback_reason
from chunk_me.observability import ObservabilityClient
from chunk_me.services.llm.base import VisionLLMProvider, VisionResult
from chunk_me.services.llm.catalog import calculate_cost_usd, get_model_spec

_VISION_SYSTEM_PROMPT = (
    "You are a technical document diagram analyst. Produce a concise, factual visual summary "
    "(3-6 sentences) covering: diagram type, visible components/blocks, pin labels/signal names, "
    "arrows/data flows, axis labels/values, and exact technical keywords visible in the image. "
    "Do not invent details that are not legible in the figure.\n"
    f"{UNTRUSTED_CONTEXT_RULE}"
)

CacheSource = Literal["db", "redis", "llm", "fallback"]
_ESTIMATED_VISION_COST_USD = 0.0005


@dataclass(frozen=True, slots=True)
class FigureCaptionInput:
    """Input snapshot for batch in-document Vision captioning with SHA-256 reuse."""

    id: UUID
    document_id: str
    filename: str
    figure_id: str
    page_number: int
    image_sha256: str
    image_bytes: bytes
    media_type: str
    nearby_caption: str | None
    existing_description: str | None
    existing_model: str | None
    persist_fn: Callable[[str, str], Awaitable[None]] | None = None


@dataclass(frozen=True, slots=True)
class FigureCaptionResult:
    """Resolved caption outcome for a single ``DocumentFigure``."""

    vision_description: str | None
    vision_model: str | None
    vision_described: bool
    cache_source: CacheSource
    cost_usd: float = 0.0
    fallback_reason: str | None = None


def build_vision_cache_key(image_sha256: str) -> str:
    """Return canonical Redis key for a SHA-256-cached figure Vision description."""
    return f"figure_caption:v1:{image_sha256}"


class VisionCaptioner:
    """Captions PDF figures lazily with DB reuse, Redis caching, budget, and fallback."""

    def __init__(
        self,
        *,
        providers: dict[str, VisionLLMProvider],
        primary_model: str = "gemini-3.5-flash-lite",
        fallback_model: str | None = "openai/gpt-4.1-mini",
        redis_client: Redis | None = None,
        budget_tracker: DailyBudgetTracker | None = None,
        observability: ObservabilityClient | None = None,
        concurrency: int = 2,
        timeout_seconds: float = 25.0,
        cache_ttl_seconds: int = 60 * 60 * 24 * 7,
    ) -> None:
        self._providers = providers
        self._primary_model = primary_model
        self._fallback_model = fallback_model
        self._redis_client = redis_client
        self._budget_tracker = budget_tracker
        self._observability = observability or ObservabilityClient.noop()
        self._semaphore = asyncio.Semaphore(max(1, concurrency))
        self._timeout_seconds = max(1.0, timeout_seconds)
        self._cache_ttl_seconds = max(60, cache_ttl_seconds)
        self._logger = get_logger(__name__)

    async def _read_redis_cache(self, cache_key: str) -> tuple[str, str] | None:
        """Read ``(description, model)`` JSON entry, falling back to legacy plain text."""
        if self._redis_client is None:
            return None
        try:
            raw = await self._redis_client.get(cache_key)
            if isinstance(raw, bytes):
                text = raw.decode("utf-8", errors="ignore").strip()
            elif isinstance(raw, str):
                text = raw.strip()
            else:
                return None
            if not text:
                return None
            if text.startswith("{"):
                try:
                    payload = json.loads(text)
                except (json.JSONDecodeError, ValueError):
                    return None
                if isinstance(payload, dict):
                    desc = str(payload.get("description") or "").strip()
                    model = str(payload.get("model") or "").strip() or self._primary_model
                    return (desc, model) if desc else None
                return None
            return text, self._primary_model
        except Exception as exc:
            self._logger.warning("vision_cache_read_failed", error=str(exc))
        return None

    async def _write_redis_cache(self, cache_key: str, description: str, model: str) -> None:
        if self._redis_client is None or not description.strip():
            return
        payload = json.dumps({"description": description.strip(), "model": model})
        try:
            await self._redis_client.set(cache_key, payload, ex=self._cache_ttl_seconds)
        except Exception as exc:
            self._logger.warning("vision_cache_write_failed", error=str(exc))

    async def _persist_safely(
        self,
        persist_fn: Callable[[str, str], Awaitable[None]] | None,
        *,
        document_id: str,
        figure_id: str,
        description: str,
        model: str,
    ) -> None:
        if persist_fn is None:
            return
        try:
            await persist_fn(description, model)
        except Exception as exc:
            self._logger.warning(
                "vision_caption_persist_failed",
                document_id=document_id,
                figure_id=figure_id,
                error=sanitize_fallback_reason(str(exc) or type(exc).__name__, max_len=240),
            )

    def _candidate_models(self) -> list[tuple[str, VisionLLMProvider]]:
        ordered: list[tuple[str, VisionLLMProvider]] = []
        seen: set[str] = set()
        for model_id in (self._primary_model, self._fallback_model):
            if not model_id or model_id in seen:
                continue
            spec = get_model_spec(model_id)
            if spec is None:
                continue
            provider = self._providers.get(spec.provider)
            if provider is None:
                continue
            seen.add(model_id)
            ordered.append((model_id, provider))
        return ordered

    async def _caption_with_fallback(
        self,
        *,
        candidates: list[tuple[str, VisionLLMProvider]],
        document_id: str,
        figure_id: str,
        page_number: int,
        image_sha256: str,
        image_bytes: bytes,
        media_type: str,
        nearby_caption: str | None,
        prompt: str,
    ) -> tuple[VisionResult | None, float, str | None]:
        """Run semaphore-bounded Vision LLM attempts with per-attempt timeout and tracing."""
        trace = self._observability.start_trace(
            name="vision_figure_caption",
            tags=["vision", "indexing"],
            metadata={
                "document_id": document_id,
                "figure_id": figure_id,
                "page_number": page_number,
                "image_sha256": image_sha256[:12],
            },
        )
        total_cost = 0.0
        last_error: str | None = None
        try:
            async with self._semaphore:
                for model_id, provider in candidates:
                    gen_span = trace.start_generation(
                        "vision_figure_caption",
                        model=model_id,
                        input_data={
                            "figure_id": figure_id,
                            "page_number": page_number,
                            "media_type": media_type,
                            "has_caption": bool(nearby_caption),
                        },
                    )
                    try:
                        result = await provider.generate_from_image(
                            image_bytes=image_bytes,
                            media_type=media_type,
                            prompt=prompt,
                            system_prompt=_VISION_SYSTEM_PROMPT,
                            model=model_id,
                            temperature=0.0,
                            timeout_seconds=self._timeout_seconds,
                        )
                        cost_usd = calculate_cost_usd(
                            result.model,
                            input_tokens=result.input_tokens,
                            output_tokens=result.output_tokens,
                        )
                        total_cost += cost_usd
                        gen_span.update(
                            model=result.model,
                            output=result.text,
                            usage_details={
                                "input": result.input_tokens,
                                "output": result.output_tokens,
                                "total": result.input_tokens + result.output_tokens,
                            },
                            cost_details={"total": cost_usd},
                        )
                        return result, total_cost, None
                    except Exception as exc:
                        last_error = sanitize_fallback_reason(
                            str(exc) or type(exc).__name__,
                            max_len=300,
                        )
                        gen_span.update(level="WARNING", status_message=last_error)
                        self._logger.warning(
                            "vision_provider_attempt_failed",
                            document_id=document_id,
                            figure_id=figure_id,
                            model=model_id,
                            error=last_error,
                        )
                    finally:
                        gen_span.end()
        finally:
            trace.end()
        return None, total_cost, last_error

    async def caption_figure(
        self,
        *,
        document_id: str,
        filename: str,
        figure_id: str,
        page_number: int,
        image_sha256: str,
        image_bytes: bytes,
        media_type: str,
        nearby_caption: str | None,
        existing_description: str | None,
        existing_model: str | None,
        persist_fn: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> FigureCaptionResult:
        """Resolve a figure description via DB -> Redis -> Vision LLM -> fallback."""
        if existing_description and existing_description.strip():
            return FigureCaptionResult(
                vision_description=existing_description.strip(),
                vision_model=existing_model,
                vision_described=True,
                cache_source="db",
            )

        cache_key = build_vision_cache_key(image_sha256)
        cached = await self._read_redis_cache(cache_key)
        if cached is not None:
            cached_desc, cached_model = cached
            await self._persist_safely(
                persist_fn,
                document_id=document_id,
                figure_id=figure_id,
                description=cached_desc,
                model=cached_model,
            )
            return FigureCaptionResult(
                vision_description=cached_desc,
                vision_model=cached_model,
                vision_described=True,
                cache_source="redis",
            )

        candidates = self._candidate_models()
        if not candidates:
            reason = "No multimodal Vision LLM provider is configured."
            self._logger.warning(
                "vision_caption_fallback",
                document_id=document_id,
                figure_id=figure_id,
                reason=reason,
            )
            return FigureCaptionResult(
                vision_description=None,
                vision_model=None,
                vision_described=False,
                cache_source="fallback",
                fallback_reason=reason,
            )

        reservation: BudgetReservation | None = None
        if self._budget_tracker is not None:
            reservation = await self._budget_tracker.reserve(_ESTIMATED_VISION_COST_USD)
            if not reservation.allowed:
                reason = "Daily global AI budget cap reached."
                self._logger.warning(
                    "vision_caption_budget_capped",
                    document_id=document_id,
                    figure_id=figure_id,
                    reason=reason,
                )
                return FigureCaptionResult(
                    vision_description=None,
                    vision_model=None,
                    vision_described=False,
                    cache_source="fallback",
                    fallback_reason=reason,
                )

        context_lines = [
            f"Document: {filename}",
            f"Figure ID: {figure_id} (Page {page_number})",
        ]
        if nearby_caption:
            context_lines.append(f"Nearby caption: {nearby_caption}")
        prompt = (
            "Describe this technical PDF figure concisely for RAG search indexing.\n"
            f"{wrap_untrusted_context(chr(10).join(context_lines))}"
        )

        result: VisionResult | None = None
        total_cost = 0.0
        last_error: str | None = None
        try:
            result, total_cost, last_error = await self._caption_with_fallback(
                candidates=candidates,
                document_id=document_id,
                figure_id=figure_id,
                page_number=page_number,
                image_sha256=image_sha256,
                image_bytes=image_bytes,
                media_type=media_type,
                nearby_caption=nearby_caption,
                prompt=prompt,
            )
        finally:
            if self._budget_tracker is not None and reservation is not None and reservation.allowed:
                with contextlib.suppress(Exception):
                    await self._budget_tracker.reconcile(reservation, actual_usd=total_cost)

        if result is not None:
            await self._write_redis_cache(cache_key, result.text, result.model)
            await self._persist_safely(
                persist_fn,
                document_id=document_id,
                figure_id=figure_id,
                description=result.text,
                model=result.model,
            )
            return FigureCaptionResult(
                vision_description=result.text,
                vision_model=result.model,
                vision_described=True,
                cache_source="llm",
                cost_usd=total_cost,
            )

        self._logger.warning(
            "vision_caption_fallback",
            document_id=document_id,
            figure_id=figure_id,
            error=last_error,
        )
        return FigureCaptionResult(
            vision_description=None,
            vision_model=None,
            vision_described=False,
            cache_source="fallback",
            fallback_reason=last_error,
        )

    async def caption_document_figures(
        self,
        items: Sequence[FigureCaptionInput],
    ) -> dict[UUID, FigureCaptionResult]:
        """Caption document figures once per unique ``image_sha256`` and reuse across siblings."""
        results: dict[UUID, FigureCaptionResult] = {}
        known_by_hash: dict[str, tuple[str, str | None]] = {}

        for item in items:
            desc = item.existing_description.strip() if item.existing_description else ""
            if desc:
                known_by_hash.setdefault(item.image_sha256, (desc, item.existing_model))
                results[item.id] = FigureCaptionResult(
                    vision_description=desc,
                    vision_model=item.existing_model,
                    vision_described=True,
                    cache_source="db",
                )

        leaders: dict[str, FigureCaptionInput] = {}
        siblings: dict[str, list[FigureCaptionInput]] = {}

        for item in items:
            if item.id in results:
                continue
            cached = known_by_hash.get(item.image_sha256)
            if cached is not None:
                cached_desc, cached_model = cached
                await self._persist_safely(
                    item.persist_fn,
                    document_id=item.document_id,
                    figure_id=item.figure_id,
                    description=cached_desc,
                    model=cached_model or self._primary_model,
                )
                results[item.id] = FigureCaptionResult(
                    vision_description=cached_desc,
                    vision_model=cached_model,
                    vision_described=True,
                    cache_source="db",
                )
                continue
            if item.image_sha256 not in leaders:
                leaders[item.image_sha256] = item
                siblings[item.image_sha256] = []
            else:
                siblings[item.image_sha256].append(item)

        if leaders:

            async def _caption_leader(
                digest: str,
                leader: FigureCaptionInput,
            ) -> tuple[str, FigureCaptionInput, FigureCaptionResult]:
                res = await self.caption_figure(
                    document_id=leader.document_id,
                    filename=leader.filename,
                    figure_id=leader.figure_id,
                    page_number=leader.page_number,
                    image_sha256=leader.image_sha256,
                    image_bytes=leader.image_bytes,
                    media_type=leader.media_type,
                    nearby_caption=leader.nearby_caption,
                    existing_description=leader.existing_description,
                    existing_model=leader.existing_model,
                    persist_fn=leader.persist_fn,
                )
                return digest, leader, res

            tasks = [
                asyncio.create_task(_caption_leader(digest, leader))
                for digest, leader in leaders.items()
            ]
            try:
                outcomes = await asyncio.gather(*tasks)
            finally:
                pending = [task for task in tasks if not task.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

            for digest, leader, res in outcomes:
                results[leader.id] = res
                for sibling in siblings[digest]:
                    if res.vision_described and res.vision_description:
                        await self._persist_safely(
                            sibling.persist_fn,
                            document_id=sibling.document_id,
                            figure_id=sibling.figure_id,
                            description=res.vision_description,
                            model=res.vision_model or self._primary_model,
                        )
                        results[sibling.id] = FigureCaptionResult(
                            vision_description=res.vision_description,
                            vision_model=res.vision_model,
                            vision_described=True,
                            cache_source="db",
                            cost_usd=0.0,
                        )
                    else:
                        results[sibling.id] = FigureCaptionResult(
                            vision_description=None,
                            vision_model=None,
                            vision_described=False,
                            cache_source="fallback",
                            cost_usd=0.0,
                            fallback_reason=res.fallback_reason,
                        )

        return results
