"""Unit tests for LangGraph ProfilerAgent HITL interrupt() and Command(resume=...)."""

import asyncio
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.db.models import DocumentIndex
from chunk_me.schemas.chunking import ChunkingConfig, ParentChildConfig, RecursiveConfig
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
    ) -> tuple[DocumentIndex, bool]:
        self.created_configs.append(config)
        row = DocumentIndex(
            id=uuid4(),
            document_id=document_id,
            config_hash="h" * 64,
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
