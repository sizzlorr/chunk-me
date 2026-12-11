"""LangGraph Ingestion Profiler Agent with Human-in-the-Loop ``interrupt()``."""

import json
from typing import Any, Literal, TypedDict, cast
from uuid import UUID, uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.core.logging import get_logger
from chunk_me.observability import ObservabilityClient
from chunk_me.schemas.chunking import (
    ChunkingConfig,
    ChunkingConfigAdapter,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.profiler import DocumentFeatures, ProfilerRecommendation
from chunk_me.services.analyzer import DocumentStructureAnalyzer
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.base import LLMProvider, LLMProviderError, MissingLLMApiKeyError

_VALID_ATX_HEADERS = frozenset({"#", "##", "###", "####", "#####", "######"})

_PROFILER_SYSTEM_PROMPT = (
    "You are an expert RAG ingestion architect. Given structural document metrics and short "
    "representative excerpts, recommend the optimal chunking strategy from: "
    "'recursive', 'parent_child', 'semantic', or 'markdown'. "
    "Guidelines: when detected_format == 'pdf', remember ATX headers are layout-inferred by "
    "pymupdf4llm and frequently miss bold sub-headers (bold_subheading_count) or merge multiple "
    "entries into oversized sections (max_section_tokens). Prefer 'semantic' for PDFs with "
    "bold_subheading_count >= 3 or multi-entry/topic-shifted layouts (such as resumes, specs, "
    "or reports with skewed max_section_tokens > 800), and for narrative or multi-topic docs "
    "lacking clear headings. Prefer 'parent_child' for dense multi-page narrative prose PDFs "
    "where precise child matching benefits from wider parent context. Reserve 'markdown' "
    "primarily for native 'markdown' documents or PDFs with balanced, fine-grained ATX "
    "hierarchies (bold_subheading_count < 3 and max_section_tokens <= 800). Choose 'recursive' "
    "for general short or uniform text. Keep reasoning concise (1-3 sentences) referencing the "
    "observed metrics."
)


class ProfilerState(TypedDict, total=False):
    """JSON-serializable LangGraph state persisted across HITL checkpoints."""

    document_id: str
    filename: str
    content_type: str
    page_count: int
    raw_text: str
    features: dict[str, Any]
    recommendation: dict[str, Any]
    approved_config: dict[str, Any]
    index_id: str
    index_status: str


class _ProfilerLLMOutput(BaseModel):
    """Flat structured-output schema compatible with Gemini JSON Schema mode."""

    strategy: Literal["recursive", "parent_child", "semantic", "markdown"]
    reasoning: str = Field(min_length=1)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    chunk_size: int = 512
    chunk_overlap: int = 64
    parent_chunk_size: int = 1200
    child_chunk_size: int = 256
    child_overlap: int = 32
    breakpoint_threshold: float = 0.75
    min_chunk_size: int = 128
    headers_to_split_on: list[str] = Field(default_factory=lambda: ["#", "##", "###"])
    max_chunk_size: int = 800
    strip_headers: bool = False


def _llm_output_to_recommendation(output: _ProfilerLLMOutput) -> ProfilerRecommendation:
    """Convert flat LLM output into a strictly validated ``ChunkingConfig`` union."""
    config: ChunkingConfig
    match output.strategy:
        case "recursive":
            chunk_size = max(32, min(8192, output.chunk_size))
            chunk_overlap = max(0, min(chunk_size - 1, output.chunk_overlap))
            config = RecursiveConfig(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        case "parent_child":
            parent_size = max(64, min(16384, output.parent_chunk_size))
            child_size = max(32, min(parent_size - 1, output.child_chunk_size))
            child_overlap = max(0, min(child_size - 1, output.child_overlap))
            config = ParentChildConfig(
                parent_chunk_size=parent_size,
                child_chunk_size=child_size,
                child_overlap=child_overlap,
            )
        case "semantic":
            threshold = round(max(0.1, min(0.99, output.breakpoint_threshold)), 2)
            min_size = max(16, min(4096, output.min_chunk_size))
            config = SemanticConfig(
                breakpoint_threshold=threshold,
                min_chunk_size=min_size,
            )
        case "markdown":
            filtered_headers = [
                h.strip() for h in output.headers_to_split_on if h.strip() in _VALID_ATX_HEADERS
            ]
            if not filtered_headers:
                filtered_headers = ["#", "##", "###"]
            max_size = max(64, min(8192, output.max_chunk_size))
            config = MarkdownConfig(
                headers_to_split_on=filtered_headers,
                max_chunk_size=max_size,
                strip_headers=output.strip_headers,
            )

    return ProfilerRecommendation(
        recommended_config=config,
        reasoning=output.reasoning.strip(),
        confidence=float(max(0.0, min(1.0, output.confidence))),
        used_fallback=False,
    )


class ProfilerAgent:
    """Orchestrates structural analysis, AI strategy recommendation, HITL pause, and indexing."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        indexing_service: IndexingService,
        llm_provider: LLMProvider | None,
        checkpointer: BaseCheckpointSaver[Any],
        analyzer: DocumentStructureAnalyzer | None = None,
        observability: ObservabilityClient | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._indexing_service = indexing_service
        self._llm_provider = llm_provider
        self._analyzer = analyzer or DocumentStructureAnalyzer()
        self._observability = observability or ObservabilityClient.noop()
        self._logger = get_logger(__name__)
        self._graph = self._build_graph(checkpointer)

    def _build_graph(
        self, checkpointer: BaseCheckpointSaver[Any]
    ) -> CompiledStateGraph[ProfilerState, None, ProfilerState, ProfilerState]:
        builder: StateGraph[ProfilerState, None, ProfilerState, ProfilerState] = StateGraph(
            ProfilerState
        )
        builder.add_node("extract_features", self._node_extract_features)
        builder.add_node("recommend_config", self._node_recommend_config)
        builder.add_node("human_approval", self._node_human_approval)
        builder.add_node("enqueue_indexing_job", self._node_enqueue_indexing_job)

        builder.add_edge(START, "extract_features")
        builder.add_edge("extract_features", "recommend_config")
        builder.add_edge("recommend_config", "human_approval")
        builder.add_edge("human_approval", "enqueue_indexing_job")
        builder.add_edge("enqueue_indexing_job", END)

        return builder.compile(checkpointer=checkpointer)

    async def _node_extract_features(self, state: ProfilerState) -> dict[str, Any]:
        trace = self._observability.start_trace(
            name="profiler_extract_features",
            tags=["profiler"],
            metadata={"document_id": state["document_id"], "filename": state["filename"]},
        )
        try:
            features = self._analyzer.analyze(
                raw_text=state["raw_text"],
                filename=state["filename"],
                content_type=state["content_type"],
                page_count=state["page_count"],
            )
            payload = features.model_dump(mode="json")
            trace.update(output=payload)
            return {"features": payload}
        finally:
            trace.end()

    async def _node_recommend_config(self, state: ProfilerState) -> dict[str, Any]:
        features = DocumentFeatures.model_validate(state["features"])
        recommendation: ProfilerRecommendation | None = None
        trace = self._observability.start_trace(
            name="profiler_recommend_config",
            tags=["profiler"],
            metadata={
                "document_id": state["document_id"],
                "detected_format": features.detected_format,
            },
            input_data=state["features"],
        )

        try:
            if self._llm_provider is not None:
                prompt = (
                    "Recommend the best chunking strategy and parameters for this document "
                    f"profile:\n{json.dumps(features.model_dump(mode='json'), indent=2)}"
                )
                gen_span = trace.start_generation(
                    "profiler_llm",
                    model="gemini-profiler",
                    input_data={"filename": state["filename"]},
                )
                try:
                    result = await self._llm_provider.generate_structured(
                        prompt=prompt,
                        system_prompt=_PROFILER_SYSTEM_PROMPT,
                        response_model=_ProfilerLLMOutput,
                        temperature=0.0,
                    )
                    recommendation = _llm_output_to_recommendation(result.parsed)
                    gen_span.update(
                        output=recommendation.model_dump(mode="json"),
                        usage_details={
                            "input": result.input_tokens,
                            "output": result.output_tokens,
                        },
                    )
                except (LLMProviderError, MissingLLMApiKeyError, ValueError) as exc:
                    gen_span.update(level="WARNING", status_message=str(exc))
                    self._logger.warning(
                        "profiler_llm_fallback",
                        document_id=state["document_id"],
                        error=str(exc),
                    )
                finally:
                    gen_span.end()

            if recommendation is None:
                recommendation = self._analyzer.recommend_heuristic(features)

            trace.update(output=recommendation.model_dump(mode="json"))
            return {"recommendation": recommendation.model_dump(mode="json")}
        finally:
            trace.end()

    async def _node_human_approval(self, state: ProfilerState) -> dict[str, Any]:
        recommendation = state["recommendation"]
        approved_payload = interrupt(
            {
                "document_id": state["document_id"],
                "features": state["features"],
                "recommended_config": recommendation["recommended_config"],
                "reasoning": recommendation["reasoning"],
            }
        )
        approved = ChunkingConfigAdapter.validate_python(approved_payload)
        return {"approved_config": approved.model_dump(mode="json")}

    async def _node_enqueue_indexing_job(self, state: ProfilerState) -> dict[str, Any]:
        document_id = UUID(state["document_id"])
        approved = ChunkingConfigAdapter.validate_python(state["approved_config"])
        trace = self._observability.start_trace(
            name="profiler_enqueue_indexing",
            tags=["profiler", approved.strategy],
            metadata={"document_id": state["document_id"], "strategy": approved.strategy},
            input_data=state["approved_config"],
        )

        try:
            async with self._session_factory() as session:
                index_row, should_process = await self._indexing_service.get_or_create_index(
                    session,
                    document_id=document_id,
                    config=approved,
                )
                await session.commit()
                index_id = index_row.id
                index_status = index_row.status

            if should_process:
                self._indexing_service.start_background_indexing_for_index(index_id=index_id)

            result_payload = {"index_id": str(index_id), "index_status": index_status}
            trace.update(output=result_payload)
            return result_payload
        finally:
            trace.end()

    async def start_profile(
        self,
        *,
        document_id: UUID,
        filename: str,
        content_type: str,
        page_count: int,
        raw_text: str,
        thread_id: str | None = None,
    ) -> tuple[str, DocumentFeatures, ProfilerRecommendation]:
        """Run structural analysis and AI recommendation, pausing at HITL ``interrupt()``."""
        resolved_thread_id = thread_id or str(uuid4())
        initial_state: ProfilerState = {
            "document_id": str(document_id),
            "filename": filename,
            "content_type": content_type,
            "page_count": page_count,
            "raw_text": raw_text,
        }
        result = cast(
            dict[str, Any],
            await self._graph.ainvoke(
                initial_state,
                config={"configurable": {"thread_id": resolved_thread_id}},
            ),
        )
        if "__interrupt__" not in result:
            raise RuntimeError("Profiler graph did not pause at human_approval interrupt.")

        features = DocumentFeatures.model_validate(result["features"])
        recommendation = ProfilerRecommendation.model_validate(result["recommendation"])
        return resolved_thread_id, features, recommendation

    async def get_pending_profile(
        self,
        *,
        thread_id: str,
    ) -> tuple[DocumentFeatures, ProfilerRecommendation] | None:
        """Read pending ``(features, recommendation)`` from the LangGraph checkpoint."""
        snapshot = await self._graph.aget_state(
            config={"configurable": {"thread_id": thread_id}},
        )
        values = (
            snapshot.values if snapshot is not None and isinstance(snapshot.values, dict) else {}
        )
        if "features" not in values or "recommendation" not in values:
            return None
        features = DocumentFeatures.model_validate(values["features"])
        recommendation = ProfilerRecommendation.model_validate(values["recommendation"])
        return features, recommendation

    async def approve_and_enqueue(
        self,
        *,
        thread_id: str,
        approved_config: ChunkingConfig,
    ) -> UUID:
        """Resume a paused Profiler thread with human-approved config and enqueue indexing."""
        result = cast(
            dict[str, Any],
            await self._graph.ainvoke(
                cast(Any, Command(resume=approved_config.model_dump(mode="json"))),
                config={"configurable": {"thread_id": thread_id}},
            ),
        )
        raw_index_id = result.get("index_id")
        if not raw_index_id:
            raise RuntimeError(f"Profiler resume for thread {thread_id} did not return index_id.")
        return UUID(str(raw_index_id))
