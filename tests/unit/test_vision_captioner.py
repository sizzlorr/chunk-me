"""Unit tests for multimodal LLM adapters and SHA-256 cached VisionCaptioner."""

from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import openai
from pydantic import SecretStr

from chunk_me.core.config import Settings
from chunk_me.services.llm.base import LLMProviderError, VisionResult
from chunk_me.services.llm.gemini import GeminiProvider
from chunk_me.services.llm.openrouter import OpenRouterProvider
from chunk_me.services.vision_captioner import (
    FigureCaptionInput,
    VisionCaptioner,
    build_vision_cache_key,
)


class _FakeVisionProvider:
    def __init__(
        self,
        *,
        text: str = "Schematic showing GP0 connected to UART0_TX.",
        error: Exception | None = None,
    ) -> None:
        self._text = text
        self._error = error
        self.calls: int = 0
        self.models: list[str | None] = []

    async def generate_from_image(
        self,
        *,
        image_bytes: bytes,
        media_type: str,
        prompt: str,
        system_prompt: str,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        timeout_seconds: float | None = None,
    ) -> VisionResult:
        _ = (
            image_bytes,
            media_type,
            prompt,
            system_prompt,
            temperature,
            max_tokens,
            timeout_seconds,
        )
        self.calls += 1
        self.models.append(model)
        if self._error is not None:
            raise self._error
        return VisionResult(
            text=self._text,
            model=model or "gemini-3.5-flash-lite",
            input_tokens=300,
            output_tokens=80,
        )


class _FakeRedis:
    def __init__(self, initial: dict[str, bytes] | None = None) -> None:
        self.store: dict[str, bytes] = dict(initial or {})
        self.writes: list[tuple[str, str, int | None]] = []

    async def get(self, key: str) -> bytes | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key] = value.encode("utf-8")
        self.writes.append((key, value, ex))


class _FakeBudget:
    def __init__(self, *, allowed: bool = True) -> None:
        self._allowed = allowed
        self.reserved: list[float] = []
        self.reconciled: list[float] = []

    async def reserve(self, estimate_usd: float) -> Any:
        self.reserved.append(estimate_usd)
        return SimpleNamespace(allowed=self._allowed, key="budget:test", reserved_usd=estimate_usd)

    async def reconcile(self, _reservation: Any, *, actual_usd: float) -> float:
        self.reconciled.append(actual_usd)
        return actual_usd


async def test_vision_captioner_reuses_db_and_redis_cache_before_llm() -> None:
    """DB description skips Redis & LLM; Redis hit persists to DB without calling LLM."""
    provider = _FakeVisionProvider()
    redis = _FakeRedis({build_vision_cache_key("b" * 64): b"Cached architecture diagram."})
    captioner = VisionCaptioner(
        providers={"gemini": provider},
        redis_client=cast(Any, redis),
    )

    db_hit = await captioner.caption_figure(
        document_id="doc-1",
        filename="manual.pdf",
        figure_id="FIG-1-1",
        page_number=1,
        image_sha256="a" * 64,
        image_bytes=b"img-a",
        media_type="image/jpeg",
        nearby_caption="Figure 1: Existing",
        existing_description="Stored DB description.",
        existing_model="gemini-3.5-flash-lite",
    )
    assert db_hit.cache_source == "db"
    assert db_hit.vision_description == "Stored DB description."
    assert db_hit.vision_described is True
    assert provider.calls == 0

    persisted: list[tuple[str, str]] = []

    async def _persist(desc: str, model: str) -> None:
        persisted.append((desc, model))

    redis_hit = await captioner.caption_figure(
        document_id="doc-1",
        filename="manual.pdf",
        figure_id="FIG-2-1",
        page_number=2,
        image_sha256="b" * 64,
        image_bytes=b"img-b",
        media_type="image/jpeg",
        nearby_caption="Figure 2: Cached",
        existing_description=None,
        existing_model=None,
        persist_fn=_persist,
    )
    assert redis_hit.cache_source == "redis"
    assert redis_hit.vision_description == "Cached architecture diagram."
    assert persisted == [("Cached architecture diagram.", "gemini-3.5-flash-lite")]
    assert provider.calls == 0


async def test_vision_captioner_falls_back_gemini_to_openrouter_and_handles_budget() -> None:
    """Primary Gemini failure falls back to OpenRouter; exhausted budget returns fallback."""
    gemini = _FakeVisionProvider(error=LLMProviderError("429 RESOURCE_EXHAUSTED"))
    openrouter = _FakeVisionProvider(text="OpenRouter pinout summary.")
    redis = _FakeRedis()
    budget = _FakeBudget(allowed=True)
    captioner = VisionCaptioner(
        providers={"gemini": gemini, "openrouter": openrouter},
        primary_model="gemini-3.5-flash-lite",
        fallback_model="openai/gpt-4.1-mini",
        redis_client=cast(Any, redis),
        budget_tracker=cast(Any, budget),
    )

    persisted: list[tuple[str, str]] = []

    async def _persist(desc: str, model: str) -> None:
        persisted.append((desc, model))

    res = await captioner.caption_figure(
        document_id="doc-2",
        filename="board.pdf",
        figure_id="FIG-5-1",
        page_number=5,
        image_sha256="c" * 64,
        image_bytes=b"img-c",
        media_type="image/jpeg",
        nearby_caption="Figure 5: Pinout",
        existing_description=None,
        existing_model=None,
        persist_fn=_persist,
    )
    assert res.cache_source == "llm"
    assert res.vision_described is True
    assert res.vision_model == "openai/gpt-4.1-mini"
    assert res.vision_description == "OpenRouter pinout summary."
    assert res.cost_usd > 0.0
    assert gemini.calls == 1
    assert openrouter.calls == 1
    assert persisted == [("OpenRouter pinout summary.", "openai/gpt-4.1-mini")]
    assert len(redis.writes) == 1
    assert len(budget.reconciled) == 1

    # Subsequent Redis cache read preserves fallback vision_model provenance.
    cached_res = await captioner.caption_figure(
        document_id="doc-1-cached",
        filename="board.pdf",
        figure_id="FIG-5-1",
        page_number=5,
        image_sha256="c" * 64,
        image_bytes=b"img-c",
        media_type="image/jpeg",
        nearby_caption=None,
        existing_description=None,
        existing_model=None,
    )
    assert cached_res.cache_source == "redis"
    assert cached_res.vision_model == "openai/gpt-4.1-mini"
    assert cached_res.vision_description == "OpenRouter pinout summary."
    assert gemini.calls == 1
    assert openrouter.calls == 1

    # Exhausted budget returns fallback without invoking providers.
    capped_captioner = VisionCaptioner(
        providers={"gemini": gemini, "openrouter": openrouter},
        budget_tracker=cast(Any, _FakeBudget(allowed=False)),
    )
    capped_res = await capped_captioner.caption_figure(
        document_id="doc-2",
        filename="board.pdf",
        figure_id="FIG-6-1",
        page_number=6,
        image_sha256="d" * 64,
        image_bytes=b"img-d",
        media_type="image/jpeg",
        nearby_caption="Figure 6: Schematic",
        existing_description=None,
        existing_model=None,
    )
    assert capped_res.cache_source == "fallback"
    assert capped_res.vision_described is False
    assert capped_res.vision_description is None
    assert "budget" in (capped_res.fallback_reason or "").lower()
    assert gemini.calls == 1
    assert openrouter.calls == 1


async def test_gemini_and_openrouter_generate_from_image_adapters() -> None:
    """Verify multimodal payload construction on GeminiProvider and OpenRouterProvider."""
    seen_gemini: dict[str, Any] = {}

    class _FakeGeminiModels:
        async def generate_content(self, **kwargs: Any) -> Any:
            seen_gemini.update(kwargs)
            return SimpleNamespace(
                text="Block diagram with SPI bus.",
                usage_metadata=SimpleNamespace(prompt_token_count=250, candidates_token_count=40),
            )

    settings = Settings(
        app_env="test",
        gemini_api_key=SecretStr("gem-key"),
        openrouter_api_key=SecretStr("or-key"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    gem = GeminiProvider(
        settings,
        genai_client=cast(Any, SimpleNamespace(aio=SimpleNamespace(models=_FakeGeminiModels()))),
        max_retries=1,
    )
    gem_res = await gem.generate_from_image(
        image_bytes=b"\xff\xd8\xff\xe0test",
        media_type="image/jpeg",
        prompt="Describe figure",
        system_prompt="Be factual",
        model="gemini-3.5-flash-lite",
    )
    assert gem_res.text == "Block diagram with SPI bus."
    assert gem_res.input_tokens == 250
    assert gem_res.output_tokens == 40
    assert len(seen_gemini["contents"]) == 2

    seen_or: dict[str, Any] = {}

    class _FakeOpenRouterCompletions:
        async def create(self, **kwargs: Any) -> Any:
            seen_or.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content="Voltage divider chart."))
                ],
                usage=SimpleNamespace(prompt_tokens=180, completion_tokens=22),
            )

    or_provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_FakeOpenRouterCompletions())),
        ),
        max_retries=1,
    )
    or_res = await or_provider.generate_from_image(
        image_bytes=b"jpeg-bytes",
        media_type="image/jpeg",
        prompt="Describe figure",
        system_prompt="Be factual",
        model="openai/gpt-4.1-mini",
    )
    assert or_res.text == "Voltage divider chart."
    assert or_res.input_tokens == 180
    assert or_res.output_tokens == 22
    user_parts = seen_or["messages"][1]["content"]
    assert user_parts[1]["type"] == "image_url"
    assert user_parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


async def test_vision_captioner_persist_failure_and_redis_model_provenance() -> None:
    """DB persist error after LLM success never calls fallback; Redis JSON keeps model name."""
    gemini = _FakeVisionProvider(text="Primary diagram summary.")
    openrouter = _FakeVisionProvider(text="Should never be called.")
    redis = _FakeRedis()
    budget = _FakeBudget(allowed=True)
    captioner = VisionCaptioner(
        providers={"gemini": gemini, "openrouter": openrouter},
        primary_model="gemini-3.5-flash-lite",
        fallback_model="openai/gpt-4.1-mini",
        redis_client=cast(Any, redis),
        budget_tracker=cast(Any, budget),
    )

    async def _failing_persist(_desc: str, _model: str) -> None:
        raise RuntimeError("transient db commit error")

    res = await captioner.caption_figure(
        document_id="doc-3",
        filename="manual.pdf",
        figure_id="FIG-1-1",
        page_number=1,
        image_sha256="e" * 64,
        image_bytes=b"img-e",
        media_type="image/jpeg",
        nearby_caption="Figure 1",
        existing_description=None,
        existing_model=None,
        persist_fn=_failing_persist,
    )
    assert res.vision_described is True
    assert res.vision_model == "gemini-3.5-flash-lite"
    assert gemini.calls == 1
    assert openrouter.calls == 0
    assert len(budget.reconciled) == 1
    assert budget.reconciled[0] > 0.0


async def test_caption_document_figures_reuses_sha256_without_redis() -> None:
    """Batch captioning reuses DB descriptions and invokes LLM once per unique image_sha256."""
    provider = _FakeVisionProvider(text="Shared schematic description.")
    captioner = VisionCaptioner(providers={"gemini": provider}, redis_client=None)

    persisted: dict[str, list[tuple[str, str]]] = {}

    def _make_persist(fig_id: str) -> Any:
        async def _persist(desc: str, model: str) -> None:
            persisted.setdefault(fig_id, []).append((desc, model))

        return _persist

    existing_id = uuid4()
    reuse_sibling_id = uuid4()
    leader_id = uuid4()
    dup_sibling_id = uuid4()

    results = await captioner.caption_document_figures(
        [
            FigureCaptionInput(
                id=existing_id,
                document_id="doc-1",
                filename="manual.pdf",
                figure_id="FIG-1-1",
                page_number=1,
                image_sha256="1" * 64,
                image_bytes=b"",
                media_type="image/jpeg",
                nearby_caption="Fig. 1: Original",
                existing_description="Pre-existing DB summary.",
                existing_model="gemini-3.5-flash-lite",
                persist_fn=_make_persist("FIG-1-1"),
            ),
            FigureCaptionInput(
                id=reuse_sibling_id,
                document_id="doc-1",
                filename="manual.pdf",
                figure_id="FIG-2-1",
                page_number=2,
                image_sha256="1" * 64,
                image_bytes=b"img-1",
                media_type="image/jpeg",
                nearby_caption="Fig. 2: Reused",
                existing_description=None,
                existing_model=None,
                persist_fn=_make_persist("FIG-2-1"),
            ),
            FigureCaptionInput(
                id=leader_id,
                document_id="doc-1",
                filename="manual.pdf",
                figure_id="FIG-3-1",
                page_number=3,
                image_sha256="2" * 64,
                image_bytes=b"img-2",
                media_type="image/jpeg",
                nearby_caption="Fig. 3: PWM LED",
                existing_description=None,
                existing_model=None,
                persist_fn=_make_persist("FIG-3-1"),
            ),
            FigureCaptionInput(
                id=dup_sibling_id,
                document_id="doc-1",
                filename="manual.pdf",
                figure_id="FIG-4-1",
                page_number=4,
                image_sha256="2" * 64,
                image_bytes=b"img-2",
                media_type="image/jpeg",
                nearby_caption="Fig. 4: Wireless LED",
                existing_description=None,
                existing_model=None,
                persist_fn=_make_persist("FIG-4-1"),
            ),
        ]
    )

    assert provider.calls == 1
    assert results[existing_id].cache_source == "db"
    assert results[reuse_sibling_id].vision_description == "Pre-existing DB summary."
    assert results[reuse_sibling_id].cache_source == "db"
    assert results[leader_id].cache_source == "llm"
    assert results[dup_sibling_id].vision_description == "Shared schematic description."
    assert results[dup_sibling_id].cache_source == "db"
    assert results[dup_sibling_id].cost_usd == 0.0
    assert persisted["FIG-2-1"] == [("Pre-existing DB summary.", "gemini-3.5-flash-lite")]
    assert persisted["FIG-3-1"] == [("Shared schematic description.", "gemini-3.5-flash-lite")]
    assert persisted["FIG-4-1"] == [("Shared schematic description.", "gemini-3.5-flash-lite")]
