"""On-demand stratified synthetic test-query generator with Redis caching."""

import inspect
import json
import re
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from redis.asyncio import Redis

from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.config import Settings
from chunk_me.core.logging import get_logger
from chunk_me.core.prompt_safety import UNTRUSTED_CONTEXT_RULE, wrap_untrusted_context
from chunk_me.observability import ObservabilityClient
from chunk_me.schemas.query_generator import (
    QuestionCategory,
    SuggestedQuestion,
    SuggestQuestionsResponse,
)
from chunk_me.services.llm.base import LLMProvider, LLMProviderError, MissingLLMApiKeyError
from chunk_me.services.llm.catalog import MODEL_CATALOG, calculate_cost_usd, is_model_available

_CACHE_TTL_SECONDS = 60 * 60 * 24  # 24 hours
_MAX_QUESTIONS = 5
_ATX_HEADING_RE = re.compile(r"^(#{1,6}\s+\S.*)$", re.MULTILINE)

_QUERY_GEN_SYSTEM_PROMPT = (
    "You are an expert RAG evaluation architect. Given a document's structural summary, "
    "headings, and stratified excerpts spanning head, middle, tail, and code/table hotspots, "
    "generate exactly 5 concise, high-signal benchmark questions to stress-test retrieval and "
    "grounded generation in an A/B Arena.\n\n"
    "Include ONE question for each category:\n"
    "1. 'fact_lookup': asks for a specific number, API name, parameter, pin, or concrete fact.\n"
    "2. 'multi_chunk_synthesis': requires combining information across 2+ sections or steps.\n"
    "3. 'tail_retrieval': specifically targets details from the middle, late chapters, or appendix "
    "excerpts (NOT just the introduction).\n"
    "4. 'comparison': asks to compare/contrast two concepts, modes, components, or trade-offs.\n"
    "5. 'abstention_probe': a plausible-sounding question closely related to the document's domain "
    "whose specific answer is NOT present in the document (to test honest abstention vs. "
    "hallucination).\n\n"
    "Keep each question self-contained (avoid vague phrases like 'in the excerpt above') and keep "
    "each rationale under 160 characters.\n"
    f"{UNTRUSTED_CONTEXT_RULE}"
)


class QueryGenerationError(RuntimeError):
    """Raised when synthetic question generation fails across all available LLM providers."""


class _GeneratedQuestionItem(BaseModel):
    """Flat structured item compatible with Gemini JSON Schema mode."""

    question: str = Field(min_length=5, max_length=500)
    category: QuestionCategory
    rationale: str = Field(default="", max_length=240)


class _GeneratedQuestionsOutput(BaseModel):
    """Structured list wrapper returned by the query-generator LLM."""

    questions: list[_GeneratedQuestionItem] = Field(default_factory=list)


def _clip_block(text: str, limit: int) -> str:
    collapsed = "\n".join(line.rstrip() for line in text.strip().splitlines()).strip()
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: max(1, limit - 3)].rstrip() + "..."


def build_stratified_document_sample(
    raw_text: str,
    features: Mapping[str, Any] | None,
    *,
    filename: str,
    max_chars: int = 5500,
) -> str:
    """Build a token-bounded head/middle/tail/hotspot sample for synthetic query generation."""
    safe_budget = max(800, max_chars)
    parts: list[str] = []

    if features:
        summary = (
            f"Document: {filename} | format={features.get('detected_format', 'unknown')} | "
            f"pages={features.get('page_count', 1)} | tokens={features.get('token_count', 0)} | "
            f"headers={features.get('header_count', 0)} | "
            f"code_ratio={features.get('code_ratio', 0)} | "
            f"table_lines={features.get('table_line_count', 0)}"
        )
    else:
        summary = f"Document: {filename} | chars={len(raw_text)}"
    parts.append(summary)

    headings = [m.group(1).strip() for m in _ATX_HEADING_RE.finditer(raw_text)]
    if headings:
        selected_headings = headings[:12]
        headings_block = "Headings:\n" + "\n".join(f"- {h[:100]}" for h in selected_headings)
        parts.append(headings_block)

    stripped = raw_text.strip()
    if not stripped:
        return "\n\n".join(parts)[:safe_budget]

    if len(stripped) <= 2200:
        parts.append(f"Full Text Excerpt:\n{stripped}")
    else:
        slice_len = 750
        max_start = max(0, len(stripped) - slice_len)
        bands: tuple[tuple[str, float], ...] = (
            ("Zone 1 (Head ~0%)", 0.0),
            ("Zone 2 (~25%)", 0.25),
            ("Zone 3 (Middle ~50%)", 0.50),
            ("Zone 4 (~75%)", 0.75),
            ("Zone 5 (Tail ~100%)", 1.0),
        )
        seen_snippets: set[str] = set()
        for label, frac in bands:
            start = min(max_start, max(0, round(max_start * frac)))
            snippet = _clip_block(stripped[start : start + slice_len], slice_len)
            if snippet and snippet not in seen_snippets:
                seen_snippets.add(snippet)
                parts.append(f"{label}:\n{snippet}")

        if features:
            raw_excerpts = features.get("sample_excerpts")
            raw_zones = features.get("sample_zones")
            if isinstance(raw_excerpts, list) and raw_excerpts:
                hotspot_text: str | None = None
                if isinstance(raw_zones, list) and len(raw_zones) == len(raw_excerpts):
                    for z_label, z_text in zip(raw_zones, raw_excerpts, strict=True):
                        if str(z_label).endswith("_hotspot") and isinstance(z_text, str):
                            hotspot_text = z_text
                            break
                if hotspot_text is None and isinstance(raw_excerpts[-1], str):
                    hotspot_text = raw_excerpts[-1]
                if hotspot_text:
                    clipped_spot = _clip_block(hotspot_text, 450)
                    if clipped_spot and clipped_spot not in seen_snippets:
                        parts.append(f"Hotspot Excerpt:\n{clipped_spot}")

    joined = "\n\n".join(parts)
    if len(joined) <= safe_budget:
        return joined
    return joined[: max(1, safe_budget - 3)].rstrip() + "..."


def _normalize_questions(raw_items: list[_GeneratedQuestionItem]) -> list[SuggestedQuestion]:
    seen_lower: set[str] = set()
    normalized: list[SuggestedQuestion] = []
    for item in raw_items:
        q_text = " ".join(item.question.split()).strip()
        if len(q_text) < 5:
            continue
        key = q_text.lower()
        if key in seen_lower:
            continue
        seen_lower.add(key)
        normalized.append(
            SuggestedQuestion(
                question=q_text[:500],
                category=item.category,
                rationale=" ".join(item.rationale.split()).strip()[:240],
            )
        )
        if len(normalized) >= _MAX_QUESTIONS:
            break
    return normalized


class QueryGeneratorService:
    """Generates and caches categorized synthetic Arena benchmark questions for a document."""

    def __init__(
        self,
        *,
        settings: Settings,
        gemini_provider: LLMProvider | None,
        openrouter_provider: LLMProvider | None = None,
        redis_client: Redis | None = None,
        observability: ObservabilityClient | None = None,
        budget_tracker: DailyBudgetTracker | None = None,
    ) -> None:
        self._settings = settings
        self._gemini_provider = gemini_provider
        self._openrouter_provider = openrouter_provider
        self._redis = redis_client
        self._observability = observability or ObservabilityClient.noop()
        self._budget_tracker = budget_tracker
        self._logger = get_logger(__name__)

    @staticmethod
    def _cache_key(document_id: UUID, sha256: str) -> str:
        return f"suggest_questions:v1:{document_id}:{sha256}"

    def _resolve_openrouter_fallback_model(self) -> str:
        for spec in MODEL_CATALOG:
            if (
                spec.provider == "openrouter"
                and spec.id == "openai/gpt-4.1-mini"
                and is_model_available(spec, self._settings)
            ):
                return spec.id
        for spec in MODEL_CATALOG:
            if spec.provider == "openrouter" and is_model_available(spec, self._settings):
                return spec.id
        return "openai/gpt-4.1-mini"

    async def _read_cache(
        self,
        *,
        cache_key: str,
        document_id: UUID,
    ) -> SuggestQuestionsResponse | None:
        if self._redis is None:
            return None
        try:
            raw_call: Any = self._redis.get(cache_key)
            raw = await raw_call if inspect.isawaitable(raw_call) else raw_call
            if not isinstance(raw, str) or not raw.strip():
                return None
            payload = json.loads(raw)
            parsed = SuggestQuestionsResponse.model_validate(
                {
                    **payload,
                    "document_id": str(document_id),
                    "cached": True,
                }
            )
            return parsed if parsed.questions else None
        except Exception as exc:
            self._logger.debug("query_generator_cache_read_failed", error=str(exc))
            return None

    async def _write_cache(self, *, cache_key: str, response: SuggestQuestionsResponse) -> None:
        if self._redis is None:
            return
        try:
            serialized = json.dumps(
                {
                    "document_id": str(response.document_id),
                    "questions": [q.model_dump(mode="json") for q in response.questions],
                    "model": response.model,
                    "cached": False,
                }
            )
            pipe = self._redis.pipeline(transaction=False)
            pipe.set(cache_key, serialized, ex=_CACHE_TTL_SECONDS)
            await pipe.execute()
        except Exception as exc:
            self._logger.debug("query_generator_cache_write_failed", error=str(exc))

    async def suggest_questions(
        self,
        *,
        document_id: UUID,
        filename: str,
        sha256: str,
        raw_text: str,
        features: Mapping[str, Any] | None = None,
        force_refresh: bool = False,
    ) -> SuggestQuestionsResponse:
        """Return 5 categorized synthetic Arena questions (using 24h Redis cache when available)."""
        cache_key = self._cache_key(document_id, sha256)
        if not force_refresh:
            cached = await self._read_cache(cache_key=cache_key, document_id=document_id)
            if cached is not None:
                return cached

        sample = build_stratified_document_sample(raw_text, features, filename=filename)
        wrapped_sample = wrap_untrusted_context(sample)
        prompt = (
            f"Generate 5 categorized benchmark questions for this document:\n\n{wrapped_sample}"
        )

        trace = self._observability.start_trace(
            name="query_generator",
            tags=["query_generator"],
            metadata={"document_id": str(document_id), "filename": filename},
            input_data={"filename": filename, "sample_chars": len(sample)},
        )

        attempts: list[tuple[str, LLMProvider, str]] = []
        if self._gemini_provider is not None:
            attempts.append(("gemini", self._gemini_provider, self._settings.profiler_model))
        if self._openrouter_provider is not None:
            attempts.append(
                (
                    "openrouter",
                    self._openrouter_provider,
                    self._resolve_openrouter_fallback_model(),
                )
            )

        last_error: str | None = None
        try:
            for provider_name, provider, model_id in attempts:
                gen_span = trace.start_generation(
                    "suggest_questions_llm",
                    model=model_id,
                    input_data={"provider": provider_name, "filename": filename},
                )
                try:
                    result = await provider.generate_structured(
                        prompt=prompt,
                        system_prompt=_QUERY_GEN_SYSTEM_PROMPT,
                        response_model=_GeneratedQuestionsOutput,
                        model=model_id,
                        temperature=0.2,
                    )
                    questions = _normalize_questions(result.parsed.questions)
                    if not questions:
                        raise ValueError("LLM returned zero valid suggested questions.")
                    total_tokens = result.input_tokens + result.output_tokens
                    cost_usd = calculate_cost_usd(
                        result.model,
                        input_tokens=result.input_tokens,
                        output_tokens=result.output_tokens,
                    )
                    if self._budget_tracker is not None and cost_usd > 0.0:
                        await self._budget_tracker.record_spend(cost_usd)
                    gen_span.update(
                        model=result.model,
                        output={"questions": [q.model_dump(mode="json") for q in questions]},
                        usage_details={
                            "input": result.input_tokens,
                            "output": result.output_tokens,
                            "total": total_tokens,
                        },
                        cost_details={"total": cost_usd},
                    )
                    response = SuggestQuestionsResponse(
                        document_id=document_id,
                        questions=questions,
                        model=result.model,
                        cached=False,
                    )
                    await self._write_cache(cache_key=cache_key, response=response)
                    trace.update(
                        output={
                            "model": response.model,
                            "question_count": len(response.questions),
                        }
                    )
                    return response
                except (LLMProviderError, MissingLLMApiKeyError, ValueError) as exc:
                    last_error = str(exc)
                    gen_span.update(level="WARNING", status_message=last_error)
                    self._logger.warning(
                        "query_generator_provider_failed",
                        provider=provider_name,
                        model=model_id,
                        error=last_error,
                    )
                finally:
                    gen_span.end()

            trace.update(
                level="ERROR",
                status_message=last_error or "No LLM provider configured",
            )
            raise QueryGenerationError(
                last_error
                or "No LLM API key configured for synthetic question generation "
                "(set GEMINI_API_KEY or OPENROUTER_API_KEY)."
            )
        finally:
            trace.end()
