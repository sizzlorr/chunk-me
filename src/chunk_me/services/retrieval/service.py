"""Two-stage hybrid retrieval service orchestrating SQL fusion, hydration, and reranking."""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.logging import get_logger
from chunk_me.db.models import Chunk, Document, DocumentIndex
from chunk_me.observability import TraceHandle
from chunk_me.schemas.retrieval import (
    FtsMode,
    ParentScoreAggregation,
    RerankerModel,
    RerankTarget,
    RetrievalMode,
    RetrievalTelemetry,
    RetrievedChunk,
    RetrieveResponse,
)
from chunk_me.services.embeddings import EmbeddingProvider, EmbeddingServiceError
from chunk_me.services.reranker import LLMListwiseReranker, Reranker, RerankerRegistry
from chunk_me.services.retrieval.hydration import (
    ChunkLevel,
    FusedCandidate,
    ParentChunkData,
    hydrate_parent_child_candidates,
)
from chunk_me.services.retrieval.rerank_stage import (
    apply_child_rerank_then_hydrate,
    apply_reranking,
    get_reranker_metadata,
)
from chunk_me.services.retrieval.sql import (
    _DENSE_ONLY_SQL,
    _HYBRID_RRF_SQL,
    _SPARSE_ONLY_SQL,
    build_relaxed_or_query,
)


class IndexNotFoundError(LookupError):
    """Raised when the target document/index does not exist or is outside session scope."""


class IndexNotReadyError(RuntimeError):
    """Raised when retrieval targets an index whose status is not ``ready``."""


@dataclass(frozen=True)
class RetrievalDefaults:
    """Public snapshot of ``HybridRetrievalService`` candidate and rerank pool defaults."""

    candidate_multiplier: int = 4
    min_candidates: int = 30
    rerank_pool_multiplier: int = 3
    min_rerank_pool: int = 20
    default_reranker_model: str | None = None
    default_llm_reranker_model: str | None = None


DEFAULT_RETRIEVAL_DEFAULTS = RetrievalDefaults()


class HybridRetrievalService:
    """Two-stage retrieval combining pgvector + PostgreSQL FTS RRF, hydration, and FlashRank."""

    def __init__(
        self,
        *,
        embedding_provider: EmbeddingProvider,
        embedding_providers: Mapping[str, EmbeddingProvider] | None = None,
        reranker: Reranker | None = None,
        reranker_registry: RerankerRegistry | None = None,
        candidate_multiplier: int = 4,
        min_candidates: int = 30,
        rerank_pool_multiplier: int = 3,
        min_rerank_pool: int = 20,
        rerank_timeout_seconds: float = 8.0,
    ) -> None:
        self._embedding_provider = embedding_provider
        self._embedding_providers: dict[str, EmbeddingProvider] = {
            "gemini": embedding_provider,
            **(dict(embedding_providers) if embedding_providers is not None else {}),
        }
        self._reranker = reranker
        self._reranker_registry = reranker_registry
        self._candidate_multiplier = max(1, candidate_multiplier)
        self._min_candidates = max(1, min_candidates)
        self._rerank_pool_multiplier = max(1, rerank_pool_multiplier)
        self._min_rerank_pool = max(1, min_rerank_pool)
        self._rerank_timeout_seconds = max(0.01, rerank_timeout_seconds)
        self._logger = get_logger(__name__)

    def retrieval_defaults(self) -> RetrievalDefaults:
        """Return effective retrieval pool and reranker model defaults for observability."""
        return RetrievalDefaults(
            candidate_multiplier=self._candidate_multiplier,
            min_candidates=self._min_candidates,
            rerank_pool_multiplier=self._rerank_pool_multiplier,
            min_rerank_pool=self._min_rerank_pool,
            default_reranker_model=self.resolve_default_reranker_model(),
            default_llm_reranker_model=self.resolve_default_llm_reranker_model(),
        )

    def resolve_default_reranker_model(self) -> str | None:
        """Return the configured default reranker model name, if any."""
        if self._reranker_registry is not None:
            return self._reranker_registry.default_model
        if self._reranker is not None:
            raw_model = getattr(self._reranker, "model_name", None)
            if isinstance(raw_model, str):
                return raw_model
        return None

    def resolve_default_llm_reranker_model(self) -> str | None:
        """Return the configured default LLM reranker model identifier, if any."""
        if self._reranker_registry is not None:
            return self._reranker_registry.default_llm_reranker_model
        if self._reranker is not None:
            raw_llm = getattr(self._reranker, "llm_model_id", None)
            if isinstance(raw_llm, str):
                return raw_llm
        return None

    def _resolve_reranker(
        self,
        reranker_model: RerankerModel | None,
        *,
        llm_reranker_model: str | None = None,
    ) -> Reranker | None:
        if self._reranker_registry is not None:
            try:
                return self._reranker_registry.resolve(
                    reranker_model,
                    llm_model_id=llm_reranker_model,
                )
            except ValueError as exc:
                self._logger.warning(
                    "reranker_resolve_failed",
                    reranker_model=reranker_model,
                    llm_reranker_model=llm_reranker_model,
                    error=str(exc),
                )
                return None
        if (
            self._reranker is not None
            and llm_reranker_model is not None
            and isinstance(self._reranker, LLMListwiseReranker)
        ):
            try:
                return self._reranker.with_model(llm_reranker_model)
            except ValueError as exc:
                self._logger.warning(
                    "reranker_resolve_failed",
                    reranker_model=reranker_model,
                    llm_reranker_model=llm_reranker_model,
                    error=str(exc),
                )
                return None
        return self._reranker

    async def retrieve(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        query: str,
        top_k: int = 5,
        use_reranker: bool = True,
        reranker_model: RerankerModel | None = None,
        llm_reranker_model: str | None = None,
        rrf_k: int = 60,
        retrieval_mode: RetrievalMode = "hybrid_rrf",
        dense_weight: float = 1.0,
        sparse_weight: float = 1.0,
        hydrate_parents: bool = True,
        rerank_target: RerankTarget = "child",
        parent_score_aggregation: ParentScoreAggregation = "max",
        fts_mode: FtsMode = "strict_with_or_fallback",
        fts_length_norm: bool = False,
        candidate_multiplier: int | None = None,
        min_candidates: int | None = None,
        rerank_pool_size: int | None = None,
        max_context_tokens: int | None = None,
        near_miss_k: int = 3,
        session_id: str | None = None,
        trace: TraceHandle | None = None,
        rerank_span_name: str = "rerank_llm",
    ) -> RetrieveResponse:
        """Execute hybrid/dense/sparse retrieval, parent hydration, and optional reranking."""
        total_started = time.perf_counter()

        index_row = await self._load_authorized_index(
            session,
            document_id=document_id,
            index_id=index_id,
            session_id=session_id,
        )
        provider = self._resolve_embedding_provider_for_index(index_row)

        if retrieval_mode == "sparse_only":
            query_vec: list[float] | None = None
            embed_ms = 0.0
        else:
            embed_started = time.perf_counter()
            query_vec = await provider.embed_query(query)
            embed_ms = (time.perf_counter() - embed_started) * 1000.0

        db_started = time.perf_counter()
        eff_near_miss_k = max(0, near_miss_k)
        fetch_k = top_k + eff_near_miss_k
        eff_mult = (
            max(1, candidate_multiplier)
            if candidate_multiplier is not None
            else self._candidate_multiplier
        )
        eff_min = max(1, min_candidates) if min_candidates is not None else self._min_candidates
        candidate_k = max(top_k * eff_mult, eff_min)
        fused_candidates = await self._execute_retrieval_query(
            session,
            index_id=index_id,
            query_text=query,
            query_vec=query_vec,
            candidate_k=candidate_k,
            rrf_k=rrf_k,
            retrieval_mode=retrieval_mode,
            dense_weight=dense_weight,
            sparse_weight=sparse_weight,
            fts_mode=fts_mode,
            fts_length_norm=fts_length_norm,
            embedding_dimensions=provider.dimensions,
        )
        parent_ids = (
            {item.parent_chunk_id for item in fused_candidates if item.parent_chunk_id is not None}
            if hydrate_parents
            else set()
        )
        parents_by_id = await self._fetch_parents(session, parent_ids)
        hydrated = hydrate_parent_child_candidates(
            fused_candidates,
            parents_by_id,
            parent_score_aggregation=parent_score_aggregation,
            rrf_k=rrf_k,
        )
        db_search_ms = (time.perf_counter() - db_started) * 1000.0

        active_reranker = (
            self._resolve_reranker(
                reranker_model,
                llm_reranker_model=llm_reranker_model,
            )
            if use_reranker
            else None
        )
        reranker_active = bool(use_reranker and active_reranker is not None)
        eff_pool_size = self._resolve_rerank_pool_size(
            top_k=top_k,
            rerank_pool_size=rerank_pool_size,
        )
        rerank_started = time.perf_counter()
        if reranker_active and hydrate_parents and parents_by_id and rerank_target == "child":
            rerank_outcome = await apply_child_rerank_then_hydrate(
                query=query,
                fused_candidates=fused_candidates,
                parents_by_id=parents_by_id,
                pre_rerank_hydrated=hydrated,
                top_k=top_k,
                return_k=fetch_k,
                reranker=active_reranker,
                pool_size=eff_pool_size,
                default_timeout_seconds=self._rerank_timeout_seconds,
                parent_score_aggregation=parent_score_aggregation,
                rrf_k=rrf_k,
                trace=trace,
                rerank_span_name=rerank_span_name,
                logger=self._logger,
            )
        else:
            rerank_outcome = await apply_reranking(
                query=query,
                hydrated=hydrated,
                top_k=top_k,
                return_k=fetch_k,
                use_reranker=reranker_active,
                reranker=active_reranker,
                pool_size=eff_pool_size,
                default_timeout_seconds=self._rerank_timeout_seconds,
                trace=trace,
                rerank_span_name=rerank_span_name,
                logger=self._logger,
            )
        ranked_chunks = rerank_outcome.chunks
        rerank_ms = (
            (time.perf_counter() - rerank_started) * 1000.0 if reranker_active and hydrated else 0.0
        )

        final_chunks = ranked_chunks[:top_k]
        near_miss_chunks = (
            ranked_chunks[top_k : top_k + eff_near_miss_k] if eff_near_miss_k > 0 else []
        )

        if max_context_tokens is not None and final_chunks:
            budgeted = self._apply_context_token_budget(
                final_chunks,
                max_context_tokens=max_context_tokens,
            )
            if eff_near_miss_k > 0 and len(budgeted) < len(final_chunks):
                budget_overflow = final_chunks[len(budgeted) :]
                near_miss_chunks = [*budget_overflow, *near_miss_chunks][:eff_near_miss_k]
            final_chunks = budgeted

        total_ms = (time.perf_counter() - total_started) * 1000.0
        dense_count = sum(1 for item in fused_candidates if item.dense_score is not None)
        sparse_count = sum(1 for item in fused_candidates if item.sparse_score is not None)
        context_tokens = sum(chunk.token_count for chunk in final_chunks)
        eff_reranker_model, reranker_max_length, eff_llm_reranker_model = (
            get_reranker_metadata(active_reranker)
            if reranker_active and rerank_outcome.candidates_scored > 0
            else (None, None, None)
        )
        hydration_enabled = bool(hydrate_parents and index_row.strategy == "parent_child")

        telemetry = RetrievalTelemetry(
            embed_ms=round(embed_ms, 2),
            db_search_ms=round(db_search_ms, 2),
            rerank_ms=round(rerank_ms, 2),
            total_ms=round(total_ms, 2),
            dense_candidates=dense_count,
            sparse_candidates=sparse_count,
            fused_candidates=len(fused_candidates),
            hydrated_candidates=len(hydrated),
            reranker_enabled=rerank_outcome.applied,
            rerank_candidates=rerank_outcome.candidates_scored,
            reranker_model=eff_reranker_model,
            llm_reranker_model=eff_llm_reranker_model,
            reranker_max_length=reranker_max_length,
            rerank_timed_out=rerank_outcome.timed_out,
            rerank_input_tokens=rerank_outcome.input_tokens,
            rerank_output_tokens=rerank_outcome.output_tokens,
            rerank_cost_usd=rerank_outcome.cost_usd,
            strategy=index_row.strategy,
            retrieval_mode=retrieval_mode,
            hydration_enabled=hydration_enabled,
            context_tokens=context_tokens,
        )
        return RetrieveResponse(
            document_id=document_id,
            index_id=index_id,
            query=query,
            chunks=final_chunks,
            near_miss_chunks=near_miss_chunks,
            telemetry=telemetry,
        )

    async def ensure_index_ready(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None,
    ) -> DocumentIndex:
        """Verify document/index session access and ensure ``status == 'ready'``."""
        return await self._load_authorized_index(
            session,
            document_id=document_id,
            index_id=index_id,
            session_id=session_id,
        )

    async def _load_authorized_index(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None,
    ) -> DocumentIndex:
        stmt = (
            select(DocumentIndex)
            .join(Document, DocumentIndex.document_id == Document.id)
            .where(
                DocumentIndex.id == index_id,
                DocumentIndex.document_id == document_id,
            )
        )
        if session_id is not None:
            stmt = stmt.where(Document.is_demo.is_(True) | (Document.session_id == session_id))
        index_row = await session.scalar(stmt)
        if index_row is None:
            raise IndexNotFoundError(f"Index {index_id} for document {document_id} was not found.")
        if index_row.status != "ready":
            raise IndexNotReadyError(
                f"Index {index_id} is not ready for retrieval (status={index_row.status})."
            )
        return index_row

    def _resolve_embedding_provider_for_index(self, index_row: DocumentIndex) -> EmbeddingProvider:
        raw_provider = (
            index_row.config.get("embedding_provider", "gemini")
            if isinstance(index_row.config, Mapping)
            else "gemini"
        )
        provider_name = str(raw_provider or "gemini")
        provider = self._embedding_providers.get(provider_name)
        if provider is None:
            raise EmbeddingServiceError(f"Embedding provider '{provider_name}' is not configured.")
        return provider

    async def _execute_retrieval_query(
        self,
        session: AsyncSession,
        *,
        index_id: UUID,
        query_text: str,
        query_vec: list[float] | None,
        candidate_k: int,
        rrf_k: int,
        retrieval_mode: RetrievalMode = "hybrid_rrf",
        dense_weight: float = 1.0,
        sparse_weight: float = 1.0,
        fts_mode: FtsMode = "strict_with_or_fallback",
        fts_length_norm: bool = False,
        embedding_dimensions: int | None = None,
    ) -> list[FusedCandidate]:
        always_or = fts_mode == "always_or"
        allow_or_fallback = fts_mode != "strict_only"
        relaxed_query_text = "" if fts_mode == "strict_only" else build_relaxed_or_query(query_text)
        ts_norm = 1 if fts_length_norm else 0
        vector_dims = embedding_dimensions or self._embedding_provider.dimensions

        if retrieval_mode == "dense_only":
            assert query_vec is not None
            stmt = text(_DENSE_ONLY_SQL).bindparams(
                bindparam("query_vec", type_=Vector(vector_dims)),
            )
            params: dict[str, object] = {
                "index_id": index_id,
                "query_vec": query_vec,
                "candidate_k": candidate_k,
                "rrf_k": rrf_k,
                "dense_weight": dense_weight,
            }
        elif retrieval_mode == "sparse_only":
            stmt = text(_SPARSE_ONLY_SQL)
            params = {
                "index_id": index_id,
                "query_text": query_text,
                "relaxed_query_text": relaxed_query_text,
                "candidate_k": candidate_k,
                "rrf_k": rrf_k,
                "sparse_weight": sparse_weight,
                "always_or": always_or,
                "allow_or_fallback": allow_or_fallback,
                "ts_norm": ts_norm,
            }
        else:
            assert query_vec is not None
            stmt = text(_HYBRID_RRF_SQL).bindparams(
                bindparam("query_vec", type_=Vector(vector_dims)),
            )
            params = {
                "index_id": index_id,
                "query_text": query_text,
                "relaxed_query_text": relaxed_query_text,
                "query_vec": query_vec,
                "candidate_k": candidate_k,
                "rrf_k": rrf_k,
                "dense_weight": dense_weight,
                "sparse_weight": sparse_weight,
                "always_or": always_or,
                "allow_or_fallback": allow_or_fallback,
                "ts_norm": ts_norm,
            }

        result = await session.execute(stmt, params)
        rows = result.mappings().all()
        return [
            FusedCandidate(
                chunk_id=UUID(str(row["chunk_id"])),
                parent_chunk_id=(
                    UUID(str(row["parent_chunk_id"]))
                    if row["parent_chunk_id"] is not None
                    else None
                ),
                chunk_level=cast(ChunkLevel, str(row["chunk_level"])),
                chunk_index=int(row["chunk_index"]),
                content=str(row["content"]),
                token_count=int(row["token_count"]),
                page_number=int(row["page_number"]) if row["page_number"] is not None else None,
                section_path=(
                    str(row["section_path"]) if row["section_path"] is not None else None
                ),
                dense_score=float(row["dense_score"]) if row["dense_score"] is not None else None,
                sparse_score=(
                    float(row["sparse_score"]) if row["sparse_score"] is not None else None
                ),
                rrf_score=float(row["rrf_score"]),
                metadata_json=(
                    dict(row["metadata_json"])
                    if isinstance(row.get("metadata_json"), Mapping)
                    else {}
                ),
            )
            for row in rows
        ]

    async def _fetch_parents(
        self,
        session: AsyncSession,
        parent_ids: set[UUID],
    ) -> dict[UUID, ParentChunkData]:
        if not parent_ids:
            return {}
        stmt = select(Chunk).where(Chunk.id.in_(parent_ids))
        parent_rows = await session.scalars(stmt)
        return {
            row.id: ParentChunkData(
                id=row.id,
                chunk_index=row.chunk_index,
                content=row.content,
                token_count=row.token_count,
                page_number=row.page_number,
                section_path=row.section_path,
                metadata_json=dict(row.metadata_json) if row.metadata_json else {},
            )
            for row in parent_rows
        }

    @staticmethod
    def _apply_context_token_budget(
        chunks: Sequence[RetrievedChunk],
        *,
        max_context_tokens: int,
    ) -> list[RetrievedChunk]:
        budgeted: list[RetrievedChunk] = []
        running_tokens = 0
        for idx, chunk in enumerate(chunks):
            if idx == 0 or running_tokens + chunk.token_count <= max_context_tokens:
                budgeted.append(chunk.model_copy(update={"final_rank": len(budgeted) + 1}))
                running_tokens += chunk.token_count
            else:
                break
        return budgeted

    def _resolve_rerank_pool_size(
        self,
        *,
        top_k: int,
        rerank_pool_size: int | None,
    ) -> int:
        if rerank_pool_size is not None:
            return max(1, rerank_pool_size)
        return max(top_k * self._rerank_pool_multiplier, self._min_rerank_pool)
