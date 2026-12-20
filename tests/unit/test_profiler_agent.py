"""Unit tests for LangGraph ProfilerAgent HITL interrupt() and Command(resume=...)."""

import asyncio
from contextlib import asynccontextmanager
from typing import Any, cast
from uuid import UUID, uuid4

from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel

from chunk_me.agents.profiler import (
    ProfilerAgent,
    _llm_output_to_recommendation,
    _ProfilerLLMOutput,
)
from chunk_me.db.models import DocumentIndex
from chunk_me.main import _LazyCheckpointerInitializer
from chunk_me.schemas.chunking import (
    ChunkingConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.profiler import DocumentFeatures, ProfilerRecommendation
from chunk_me.services.llm.base import LLMResult, MissingLLMApiKeyError


class _StubLLMProvider:
    """Stub LLMProvider returning a deterministic structured recommendation or failing."""

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail
        self.calls = 0

    async def generate_structured[T: BaseModel](
        self,
        *,
        prompt: str,
        system_prompt: str,
        response_model: type[T],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        _ = (prompt, system_prompt, model, temperature)
        self.calls += 1
        if self._fail:
            raise MissingLLMApiKeyError("No Gemini key in unit test")
        parsed = response_model.model_validate(
            {
                "strategy": "parent_child",
                "reasoning": "Multi-section technical prose suits parent-child hydration.",
                "confidence": 0.91,
                "parent_chunk_size": 1000,
                "child_chunk_size": 220,
                "child_overlap": 30,
            }
        )
        return LLMResult(parsed=parsed, raw_text="{}", model="gemini-3.5-flash-lite")


class _StubIndexingService:
    """Spy IndexingService recording get_or_create_index and background trigger calls."""

    def __init__(self) -> None:
        self.created_configs: list[ChunkingConfig] = []
        self.started_index_ids: list[UUID] = []

    async def get_or_create_index(
        self,
        _session: Any,
        *,
        document_id: UUID,
        config: ChunkingConfig,
        name: str | None = None,
    ) -> tuple[DocumentIndex, bool]:
        self.created_configs.append(config)
        row = DocumentIndex(
            id=uuid4(),
            document_id=document_id,
            config_hash="h" * 64,
            name=name,
            strategy=config.strategy,
            config=config.model_dump(mode="json"),
            status="pending",
            total_chunks=0,
            embedded_chunks=0,
        )
        return row, True

    def start_background_indexing_for_index(self, *, index_id: UUID) -> asyncio.Task[None]:
        self.started_index_ids.append(index_id)

        async def _noop() -> None:
            return None

        return asyncio.create_task(_noop())


class _FakeSession:
    async def commit(self) -> None:
        return None


def _fake_session_factory() -> Any:
    @asynccontextmanager
    async def _ctx() -> Any:
        yield _FakeSession()

    return _ctx


async def test_profiler_agent_interrupts_and_resumes_with_user_override() -> None:
    """start_profile pauses at interrupt(); approve_and_enqueue resumes with edited config."""
    llm = _StubLLMProvider(fail=False)
    indexer = _StubIndexingService()
    agent = ProfilerAgent(
        session_factory=_fake_session_factory(),
        indexing_service=indexer,  # type: ignore[arg-type]
        llm_provider=llm,
        checkpointer=MemorySaver(),
    )
    doc_id = uuid4()

    thread_id, features, recommendation = await agent.start_profile(
        document_id=doc_id,
        filename="paper.pdf",
        content_type="application/pdf",
        page_count=5,
        raw_text="# Overview\nDense technical text describing hybrid retrieval.\n\nMore prose.",
    )

    assert llm.calls == 1
    assert features.detected_format == "pdf"
    assert isinstance(recommendation.recommended_config, ParentChildConfig)
    assert recommendation.used_fallback is False

    # User overrides the AI recommendation with a custom RecursiveConfig before approving.
    override_cfg = RecursiveConfig(chunk_size=300, chunk_overlap=45)
    index_id = await agent.approve_and_enqueue(
        thread_id=thread_id,
        approved_config=override_cfg,
    )

    assert len(indexer.created_configs) == 1
    assert indexer.created_configs[0] == override_cfg
    assert indexer.started_index_ids == [index_id]


async def test_profiler_agent_falls_back_to_heuristic_when_llm_unavailable() -> None:
    """MissingLLMApiKeyError triggers deterministic heuristic recommendation cleanly."""
    llm = _StubLLMProvider(fail=True)
    indexer = _StubIndexingService()
    agent = ProfilerAgent(
        session_factory=_fake_session_factory(),
        indexing_service=indexer,  # type: ignore[arg-type]
        llm_provider=llm,
        checkpointer=MemorySaver(),
    )

    _thread_id, _features, recommendation = await agent.start_profile(
        document_id=uuid4(),
        filename="notes.txt",
        content_type="text/plain",
        page_count=1,
        raw_text="Short plain text document with simple paragraphs.",
    )

    assert recommendation.used_fallback is True
    assert isinstance(recommendation.recommended_config, RecursiveConfig)


async def test_profiler_agent_get_pending_profile_hydrates_paused_state() -> None:
    """get_pending_profile restores paused features and recommendation for refresh recovery."""
    llm = _StubLLMProvider(fail=False)
    indexer = _StubIndexingService()
    agent = ProfilerAgent(
        session_factory=_fake_session_factory(),
        indexing_service=indexer,  # type: ignore[arg-type]
        llm_provider=llm,
        checkpointer=MemorySaver(),
    )

    assert await agent.get_pending_profile(thread_id="missing-thread-id") is None

    thread_id, expected_features, expected_rec = await agent.start_profile(
        document_id=uuid4(),
        filename="spec.pdf",
        content_type="application/pdf",
        page_count=4,
        raw_text="# Spec\nDetailed engineering architecture narrative.\n\nMore prose.",
    )
    restored = await agent.get_pending_profile(thread_id=thread_id)
    assert restored is not None
    restored_features, restored_rec = restored
    assert restored_features == expected_features
    assert restored_rec == expected_rec


def test_llm_output_forwards_parameters_and_caps_uncapped_semantic_on_code_pdf() -> None:
    """_llm_output_to_recommendation forwards bounds and hardens uncapped Semantic + confidence."""
    direct_pc = _llm_output_to_recommendation(
        _ProfilerLLMOutput(
            strategy="parent_child",
            reasoning="Technical prose and code benefit from overlapping parents.",
            confidence=0.84,
            parent_chunk_size=1200,
            parent_overlap=140,
            child_chunk_size=256,
            child_overlap=32,
            contextual_prefix=True,
        )
    )
    assert isinstance(direct_pc.recommended_config, ParentChildConfig)
    assert direct_pc.recommended_config.parent_overlap == 140
    assert direct_pc.recommended_config.contextual_prefix is True

    # Simulate LLM picking uncapped Semantic at 0.95 confidence on a 54-page code PDF.
    pico_features = DocumentFeatures(
        char_count=90_000,
        word_count=14_000,
        token_count=18_500,
        page_count=54,
        paragraph_count=200,
        avg_paragraph_tokens=85.0,
        paragraph_token_p95=280.0,
        header_count=20,
        header_density_per_1k_tokens=1.1,
        max_header_depth=3,
        code_block_count=12,
        code_ratio=0.22,
        late_code_ratio=0.35,
        max_code_block_tokens=680,
        has_mixed_code_and_prose=True,
        table_line_count=40,
        table_ratio=0.04,
        list_item_count=50,
        bold_subheading_count=10,
        max_section_tokens=2400,
        detected_format="pdf",
        sample_zones=["10%", "30%", "50%", "70%", "90%", "code_hotspot"],
        sample_excerpts=["Intro", "Code"],
    )
    raw_semantic = _ProfilerLLMOutput(
        strategy="semantic",
        reasoning="Detected bold sub-headings.",
        confidence=0.95,
        breakpoint_threshold=0.8,
        min_chunk_size=100,
        semantic_max_chunk_size=0,  # uncapped
        contextual_prefix=True,
    )
    hardened = _llm_output_to_recommendation(raw_semantic, features=pico_features)

    # Strategy stays transparent ("semantic"), while max_chunk_size, confidence & warnings clamp.
    assert isinstance(hardened.recommended_config, SemanticConfig)
    assert hardened.recommended_config.max_chunk_size is not None
    assert 800 <= hardened.recommended_config.max_chunk_size <= 1024
    assert hardened.recommended_config.contextual_prefix is True
    assert hardened.confidence_tier == "medium"
    assert hardened.confidence <= 0.79
    assert any("Capped Semantic max_chunk_size" in w for w in hardened.risk_warnings)
    assert any("2-pass" in w or "OpenRouter" in w for w in hardened.risk_warnings)
    assert hardened.calibration_factors
    assert isinstance(hardened.alternative_config, ParentChildConfig)
    assert hardened.alternative_config.contextual_prefix is True


async def test_profiler_agent_logs_actual_langfuse_model_usage_and_cost() -> None:
    """profiler_llm generation span records resolved model, total tokens, and USD cost."""

    class _SpyGenSpan:
        def __init__(self, *, name: str, model: str) -> None:
            self.name = name
            self.start_model = model
            self.updates: list[dict[str, Any]] = []
            self.ended = False

        def update(self, **kwargs: Any) -> None:
            self.updates.append(kwargs)

        def end(self) -> None:
            self.ended = True

    class _SpyTrace:
        def __init__(self) -> None:
            self.generations: list[_SpyGenSpan] = []

        def start_generation(self, name: str, *, model: str, **_kwargs: Any) -> _SpyGenSpan:
            span = _SpyGenSpan(name=name, model=model)
            self.generations.append(span)
            return span

        def update(self, **_kwargs: Any) -> None:
            return None

        def end(self) -> None:
            return None

    class _SpyObs:
        def __init__(self) -> None:
            self.traces: list[tuple[str, _SpyTrace]] = []

        def start_trace(self, *, name: str, **_kwargs: Any) -> _SpyTrace:
            tr = _SpyTrace()
            self.traces.append((name, tr))
            return tr

    class _CountingLLM(_StubLLMProvider):
        async def generate_structured[T: BaseModel](
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[T],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> LLMResult[T]:
            res = await super().generate_structured(
                prompt=prompt,
                system_prompt=system_prompt,
                response_model=response_model,
                model=model,
                temperature=temperature,
            )
            return LLMResult(
                parsed=res.parsed,
                raw_text=res.raw_text,
                model="gemini-3.5-flash-lite",
                input_tokens=420,
                output_tokens=110,
            )

    obs = _SpyObs()
    agent = ProfilerAgent(
        session_factory=_fake_session_factory(),
        indexing_service=_StubIndexingService(),  # type: ignore[arg-type]
        llm_provider=_CountingLLM(),
        checkpointer=MemorySaver(),
        observability=obs,  # type: ignore[arg-type]
    )
    await agent.start_profile(
        document_id=uuid4(),
        filename="manual.pdf",
        content_type="application/pdf",
        page_count=6,
        raw_text="# Manual\nClean technical specification text.\n\nDetails follow.",
    )

    rec_trace = next(tr for name, tr in obs.traces if name == "profiler_recommend_config")
    assert len(rec_trace.generations) == 1
    gen = rec_trace.generations[0]
    assert gen.name == "profiler_llm"
    assert gen.start_model == ""
    assert gen.ended is True
    assert gen.updates[-1]["model"] == "gemini-3.5-flash-lite"
    assert gen.updates[-1]["usage_details"] == {"input": 420, "output": 110, "total": 530}
    assert gen.updates[-1]["cost_details"]["total"] > 0.0


def test_profiler_schemas_deserialize_legacy_m4_payloads() -> None:
    """Legacy M4 DocumentFeatures & ProfilerRecommendation JSON payloads load with M13 defaults."""
    legacy_features = DocumentFeatures.model_validate(
        {
            "char_count": 1200,
            "word_count": 200,
            "token_count": 300,
            "page_count": 2,
            "paragraph_count": 4,
            "avg_paragraph_tokens": 75.0,
            "header_count": 2,
            "header_density_per_1k_tokens": 6.67,
            "max_header_depth": 2,
            "code_block_count": 0,
            "code_ratio": 0.0,
            "table_line_count": 0,
            "table_ratio": 0.0,
            "list_item_count": 3,
            "detected_format": "pdf",
            "sample_excerpts": ["Intro snippet"],
        }
    )
    assert legacy_features.max_code_block_tokens == 0
    assert legacy_features.paragraph_token_p95 == 0.0
    assert legacy_features.late_code_ratio == 0.0
    assert legacy_features.has_mixed_code_and_prose is False
    assert legacy_features.sample_zones == []
    assert legacy_features.header_footer_blocks_stripped == 0
    assert legacy_features.header_footer_samples == []
    assert legacy_features.dot_leader_line_count == 0
    assert legacy_features.dot_leader_char_ratio == 0.0

    legacy_rec = ProfilerRecommendation.model_validate(
        {
            "recommended_config": {
                "strategy": "semantic",
                "breakpoint_threshold": 0.8,
                "min_chunk_size": 100,
                "max_chunk_size": None,
            },
            "reasoning": "Legacy semantic recommendation.",
            "confidence": 0.95,
            "used_fallback": False,
        }
    )
    assert legacy_rec.confidence_tier == "medium"
    assert legacy_rec.calibration_factors == []
    assert legacy_rec.risk_warnings == []
    assert legacy_rec.alternative_config is None


async def test_profiler_agent_invokes_ensure_ready_before_checkpoint_ops() -> None:
    """ProfilerAgent calls ensure_ready before start_profile, get_pending_profile, and resume."""
    ready_calls = 0

    async def _ensure_ready() -> None:
        nonlocal ready_calls
        ready_calls += 1

    agent = ProfilerAgent(
        session_factory=_fake_session_factory(),
        indexing_service=_StubIndexingService(),  # type: ignore[arg-type]
        llm_provider=_StubLLMProvider(),
        checkpointer=MemorySaver(),
        ensure_ready=_ensure_ready,
    )

    thread_id, _, rec = await agent.start_profile(
        document_id=uuid4(),
        filename="notes.md",
        content_type="text/markdown",
        page_count=1,
        raw_text="# Intro\n\nShort clean document.",
    )
    assert ready_calls == 1

    pending = await agent.get_pending_profile(thread_id=thread_id)
    assert pending is not None
    assert ready_calls == 2

    await agent.approve_and_enqueue(
        thread_id=thread_id,
        approved_config=rec.recommended_config,
    )
    assert ready_calls == 3


async def test_lazy_checkpointer_initializer_opens_once_and_skips_unopened_close() -> None:
    """_LazyCheckpointerInitializer deduplicates concurrent open/setup and guards aclose."""

    class _SpyPool:
        def __init__(self) -> None:
            self.open_calls = 0
            self.close_calls = 0

        async def open(self) -> None:
            self.open_calls += 1
            await asyncio.sleep(0.01)

        async def close(self) -> None:
            self.close_calls += 1

    class _SpyCheckpointer:
        def __init__(self) -> None:
            self.setup_calls = 0

        async def setup(self) -> None:
            self.setup_calls += 1
            await asyncio.sleep(0.01)

    unopened_pool = _SpyPool()
    unopened_init = _LazyCheckpointerInitializer(
        cast(Any, unopened_pool),
        cast(Any, _SpyCheckpointer()),
    )
    await unopened_init.aclose()
    assert unopened_pool.open_calls == 0
    assert unopened_pool.close_calls == 0

    pool = _SpyPool()
    checkpointer = _SpyCheckpointer()
    initializer = _LazyCheckpointerInitializer(cast(Any, pool), cast(Any, checkpointer))

    await asyncio.gather(
        initializer.ensure_ready(),
        initializer.ensure_ready(),
        initializer.ensure_ready(),
    )
    assert pool.open_calls == 1
    assert checkpointer.setup_calls == 1

    await initializer.aclose()
    await initializer.aclose()
    assert pool.close_calls == 1


async def test_profiler_agent_forwards_spatial_stats_and_clamps_hallucinated_strip() -> None:
    """ProfilerAgent forwards spatial stats and clamps unsupported strip_headers_footers."""

    class _HallucinatingStripLLM:
        async def generate_structured[T: BaseModel](
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[T],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> LLMResult[T]:
            _ = (prompt, system_prompt, model, temperature)
            parsed = response_model.model_validate(
                {
                    "strategy": "recursive",
                    "reasoning": "Clean text.",
                    "confidence": 0.84,
                    "chunk_size": 512,
                    "chunk_overlap": 64,
                    "strip_headers_footers": True,
                }
            )
            return LLMResult(parsed=parsed, raw_text="{}", model="gemini-3.5-flash-lite")

    agent = ProfilerAgent(
        session_factory=_fake_session_factory(),
        indexing_service=_StubIndexingService(),  # type: ignore[arg-type]
        llm_provider=_HallucinatingStripLLM(),
        checkpointer=MemorySaver(),
    )

    _, no_strip_features, no_strip_rec = await agent.start_profile(
        document_id=uuid4(),
        filename="clean.pdf",
        content_type="application/pdf",
        page_count=2,
        raw_text="Short clean document.",
        header_footer_blocks_stripped=0,
    )
    assert no_strip_features.header_footer_blocks_stripped == 0
    assert no_strip_rec.recommended_config.strip_headers_footers is False

    _, strip_features, strip_rec = await agent.start_profile(
        document_id=uuid4(),
        filename="headers.pdf",
        content_type="application/pdf",
        page_count=6,
        raw_text="Manual body text.",
        header_footer_blocks_stripped=6,
        header_footer_samples=["ACME Header"],
    )
    assert strip_features.header_footer_blocks_stripped == 6
    assert strip_features.header_footer_samples == ["ACME Header"]
    assert strip_rec.recommended_config.strip_headers_footers is True

    direct_rec = _llm_output_to_recommendation(
        _ProfilerLLMOutput(
            strategy="recursive",
            reasoning="Test",
            normalize_dot_leaders=True,
            table_format="key_value",
        )
    )
    assert direct_rec.recommended_config.normalize_dot_leaders is True
    assert direct_rec.recommended_config.table_format == "key_value"
