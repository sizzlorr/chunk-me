"""LangGraph Ingestion Profiler Agent with Human-in-the-Loop ``interrupt()``."""

import json
from collections.abc import Awaitable, Callable
from typing import Any, Literal, TypedDict, cast
from uuid import UUID, uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.logging import get_logger
from chunk_me.core.prompt_safety import UNTRUSTED_CONTEXT_RULE, wrap_untrusted_context
from chunk_me.observability import ObservabilityClient
from chunk_me.schemas.chunking import (
    ChunkingConfig,
    ChunkingConfigAdapter,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.profiler import ConfidenceTier, DocumentFeatures, ProfilerRecommendation
from chunk_me.services.analyzer import DocumentStructureAnalyzer, calibrate_recommendation
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.base import LLMProvider, LLMProviderError, MissingLLMApiKeyError
from chunk_me.services.llm.catalog import calculate_cost_usd

_VALID_ATX_HEADERS = frozenset({"#", "##", "###", "####", "#####", "######"})

_PROFILER_SYSTEM_PROMPT = (
    "You are an expert RAG ingestion architect. Given structural document metrics, "
    "stratified 5-zone excerpts (including late-section code/table hotspots), recommend the "
    "optimal chunking strategy from: 'recursive', 'parent_child', 'semantic', or 'markdown'. "
    "Guidelines:\n"
    "1. Large mixed technical PDFs (page_count >= 8 or token_count >= 6000 with "
    "has_mixed_code_and_prose, code_ratio >= 0.08, table_ratio >= 0.05, or "
    "max_code_block_tokens >= 200): prefer 'parent_child' (with parent_overlap=96..160 and "
    "contextual_prefix=True) or 'recursive' (contextual_prefix=True). Do NOT blindly choose "
    "'semantic' just because bold_subheading_count >= 3 or max_section_tokens > 800, since "
    "Semantic Breakpoints runs a slower 2-pass sentence embedding pipeline.\n"
    "2. Semantic bounds: if you choose 'semantic' on any document with code blocks, dense tables, "
    "or token_count >= 3000, set semantic_max_chunk_size between 800 and 1024 (NEVER 0/uncapped). "
    "Only use semantic_max_chunk_size=0 on short, clean prose documents (< 3000 tokens).\n"
    "3. Multi-section docs: set contextual_prefix=True when page_count >= 4 or header_count >= 3.\n"
    "4. Native Markdown or balanced short PDFs without bold subheading skew: use 'markdown'. Short "
    "uniform docs: use 'recursive'.\n"
    "5. PDF cleanup, tables & figures: set strip_headers_footers=True if "
    "header_footer_blocks_stripped > 0, normalize_dot_leaders=True if "
    "dot_leader_line_count >= 15 or dot_leader_char_ratio >= 0.05, "
    "table_format='key_value' if table_line_count >= 25 or table_ratio >= 0.05, and "
    "include_figures=True if figure_count > 0 with diagrams/captions.\n"
    "6. Calibrate confidence strictly: 0.80-0.88 ONLY for clean, uniform, single-format docs; "
    "0.65-0.79 for multi-page technical PDFs with mixed code/tables/late-section skew; "
    "0.45-0.64 for highly heterogeneous or ambiguous layouts. Include concise risk_warnings "
    "when chunk variance, late-section code, or 2-pass quota limits apply. Keep reasoning "
    "concise (1-3 sentences) citing observed metrics.\n"
    f"{UNTRUSTED_CONTEXT_RULE}"
)


class ProfilerState(TypedDict, total=False):
    """JSON-serializable LangGraph state persisted across HITL checkpoints."""

    document_id: str
    filename: str
    content_type: str
    page_count: int
    raw_text: str
    header_footer_blocks_stripped: int
    header_footer_samples: list[str]
    figure_count: int
    figure_samples: list[str]
    features: dict[str, Any]
    recommendation: dict[str, Any]
    approved_config: dict[str, Any]
    approved_name: str | None
    index_id: str
    index_status: str


class _ProfilerLLMOutput(BaseModel):
    """Flat structured-output schema compatible with Gemini JSON Schema mode."""

    strategy: Literal["recursive", "parent_child", "semantic", "markdown"]
    reasoning: str = Field(min_length=1)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    chunk_size: int = 512
    chunk_overlap: int = 64
    parent_chunk_size: int = 1200
    parent_overlap: int = 0
    child_chunk_size: int = 256
    child_overlap: int = 32
    breakpoint_threshold: float = 0.75
    min_chunk_size: int = 128
    semantic_max_chunk_size: int = 1024
    headers_to_split_on: list[str] = Field(default_factory=lambda: ["#", "##", "###"])
    max_chunk_size: int = 800
    strip_headers: bool = False
    contextual_prefix: bool = False
    strip_headers_footers: bool = False
    normalize_dot_leaders: bool = False
    table_format: Literal["markdown", "key_value"] = "markdown"
    include_figures: bool = False
    risk_warnings: list[str] = Field(default_factory=list)


def _llm_output_to_recommendation(
    output: _ProfilerLLMOutput,
    features: DocumentFeatures | None = None,
) -> ProfilerRecommendation:
    """Convert flat LLM output into a validated, calibrated ``ChunkingConfig`` recommendation."""
    config: ChunkingConfig
    match output.strategy:
        case "recursive":
            chunk_size = max(32, min(8192, output.chunk_size))
            chunk_overlap = max(0, min(chunk_size - 1, output.chunk_overlap))
            config = RecursiveConfig(
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
        case "parent_child":
            parent_size = max(64, min(16384, output.parent_chunk_size))
            parent_overlap = max(0, min(parent_size - 1, output.parent_overlap))
            child_size = max(32, min(parent_size - 1, output.child_chunk_size))
            child_overlap = max(0, min(child_size - 1, output.child_overlap))
            config = ParentChildConfig(
                parent_chunk_size=parent_size,
                parent_overlap=parent_overlap,
                child_chunk_size=child_size,
                child_overlap=child_overlap,
            )
        case "semantic":
            threshold = round(max(0.1, min(0.99, output.breakpoint_threshold)), 2)
            min_size = max(16, min(4096, output.min_chunk_size))
            semantic_max_size: int | None = (
                None
                if output.semantic_max_chunk_size <= 0
                else max(max(64, min_size), min(8192, output.semantic_max_chunk_size))
            )
            config = SemanticConfig(
                breakpoint_threshold=threshold,
                min_chunk_size=min_size,
                max_chunk_size=semantic_max_size,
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

    config = config.model_copy(
        update={
            "contextual_prefix": output.contextual_prefix,
            "strip_headers_footers": output.strip_headers_footers,
            "normalize_dot_leaders": output.normalize_dot_leaders,
            "table_format": output.table_format,
            "include_figures": output.include_figures,
        }
    )

    raw_conf = float(max(0.0, min(1.0, output.confidence)))
    raw_tier: ConfidenceTier = (
        "high" if raw_conf >= 0.80 else ("medium" if raw_conf >= 0.65 else "low")
    )
    cleaned_warnings = [w.strip() for w in output.risk_warnings if w.strip()]
    rec = ProfilerRecommendation(
        recommended_config=config,
        reasoning=output.reasoning.strip(),
        confidence=raw_conf,
        confidence_tier=raw_tier,
        risk_warnings=cleaned_warnings,
        used_fallback=False,
    )
    if features is not None:
        return calibrate_recommendation(rec, features)
    return rec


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
        budget_tracker: DailyBudgetTracker | None = None,
        ensure_ready: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._indexing_service = indexing_service
        self._llm_provider = llm_provider
        self._analyzer = analyzer or DocumentStructureAnalyzer()
        self._observability = observability or ObservabilityClient.noop()
        self._budget_tracker = budget_tracker
        self._ensure_ready = ensure_ready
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
            if state.get("features"):
                trace.update(output=state["features"])
                return {}
            features = self._analyzer.analyze(
                raw_text=state["raw_text"],
                filename=state["filename"],
                content_type=state["content_type"],
                page_count=state["page_count"],
                header_footer_blocks_stripped=int(state.get("header_footer_blocks_stripped", 0)),
                header_footer_samples=list(state.get("header_footer_samples") or []),
                figure_count=int(state.get("figure_count", 0)),
                figure_samples=list(state.get("figure_samples") or []),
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
                serialized_features = wrap_untrusted_context(
                    json.dumps(features.model_dump(mode="json"), indent=2)
                )
                prompt = (
                    "Recommend the best chunking strategy and parameters for this document "
                    f"profile:\n{serialized_features}"
                )
                gen_span = trace.start_generation(
                    "profiler_llm",
                    model="",
                    input_data={"filename": state["filename"]},
                )
                try:
                    result = await self._llm_provider.generate_structured(
                        prompt=prompt,
                        system_prompt=_PROFILER_SYSTEM_PROMPT,
                        response_model=_ProfilerLLMOutput,
                        temperature=0.0,
                    )
                    recommendation = _llm_output_to_recommendation(
                        result.parsed,
                        features=features,
                    )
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
                        output=recommendation.model_dump(mode="json"),
                        usage_details={
                            "input": result.input_tokens,
                            "output": result.output_tokens,
                            "total": total_tokens,
                        },
                        cost_details={"total": cost_usd},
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
        approved_name: str | None = None
        if isinstance(approved_payload, dict) and "__chunkme_approve__" in approved_payload:
            approved = ChunkingConfigAdapter.validate_python(approved_payload["config"])
            raw_name = approved_payload.get("name")
            if isinstance(raw_name, str) and raw_name.strip():
                approved_name = raw_name.strip()[:120]
        else:
            approved = ChunkingConfigAdapter.validate_python(approved_payload)
        return {
            "approved_config": approved.model_dump(mode="json"),
            "approved_name": approved_name,
        }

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
                    name=state.get("approved_name"),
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
        header_footer_blocks_stripped: int = 0,
        header_footer_samples: list[str] | None = None,
        figure_count: int = 0,
        figure_samples: list[str] | None = None,
        thread_id: str | None = None,
    ) -> tuple[str, DocumentFeatures, ProfilerRecommendation]:
        """Run structural analysis and AI recommendation, pausing at HITL ``interrupt()``."""
        if self._ensure_ready is not None:
            await self._ensure_ready()
        resolved_thread_id = thread_id or str(uuid4())
        # Analyze before entering LangGraph so full raw_text is never persisted in checkpoints.
        precomputed_features = self._analyzer.analyze(
            raw_text=raw_text,
            filename=filename,
            content_type=content_type,
            page_count=page_count,
            header_footer_blocks_stripped=header_footer_blocks_stripped,
            header_footer_samples=list(header_footer_samples or []),
            figure_count=max(0, figure_count),
            figure_samples=list(figure_samples or []),
        )
        initial_state: ProfilerState = {
            "document_id": str(document_id),
            "filename": filename,
            "content_type": content_type,
            "page_count": page_count,
            "header_footer_blocks_stripped": header_footer_blocks_stripped,
            "header_footer_samples": list(header_footer_samples or []),
            "figure_count": max(0, figure_count),
            "figure_samples": list(figure_samples or []),
            "features": precomputed_features.model_dump(mode="json"),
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
        if self._ensure_ready is not None:
            await self._ensure_ready()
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
        name: str | None = None,
    ) -> UUID:
        """Resume a paused Profiler thread with human-approved config and enqueue indexing."""
        if self._ensure_ready is not None:
            await self._ensure_ready()
        resume_payload: dict[str, Any] = (
            {
                "__chunkme_approve__": True,
                "config": approved_config.model_dump(mode="json"),
                "name": name,
            }
            if name is not None
            else approved_config.model_dump(mode="json")
        )
        result = cast(
            dict[str, Any],
            await self._graph.ainvoke(
                cast(Any, Command(resume=resume_payload)),
                config={"configurable": {"thread_id": thread_id}},
            ),
        )
        raw_index_id = result.get("index_id")
        if not raw_index_id:
            raise RuntimeError(f"Profiler resume for thread {thread_id} did not return index_id.")
        return UUID(str(raw_index_id))
