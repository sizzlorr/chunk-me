"""Unit tests for parent-child hydration and deduplication logic."""

from uuid import uuid4

from chunk_me.services.retrieval import (
    FusedCandidate,
    ParentChunkData,
    hydrate_parent_child_candidates,
)


def test_standard_chunks_pass_through_with_sequential_raw_ranks() -> None:
    """Standard chunks preserve identity, scores, no excerpt, and 1-based raw_rank."""
    c1 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=None,
        chunk_level="standard",
        chunk_index=0,
        content="Alpha chunk",
        token_count=4,
        page_number=1,
        section_path="Intro",
        dense_score=0.9,
        sparse_score=0.4,
        rrf_score=0.032,
    )
    c2 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=None,
        chunk_level="standard",
        chunk_index=1,
        content="Beta chunk",
        token_count=4,
        page_number=2,
        section_path=None,
        dense_score=0.7,
        sparse_score=None,
        rrf_score=0.016,
    )

    hydrated = hydrate_parent_child_candidates([c1, c2], {})

    assert len(hydrated) == 2
    assert hydrated[0].chunk_id == c1.chunk_id
    assert hydrated[0].source_chunk_id == c1.chunk_id
    assert hydrated[0].matched_excerpt is None
    assert hydrated[0].raw_rank == 1
    assert hydrated[1].chunk_id == c2.chunk_id
    assert hydrated[1].raw_rank == 2


def test_parent_child_deduplication_retains_best_child_scores_and_excerpt() -> None:
    """Multiple matching children under one parent deduplicate to the top child's scores."""
    parent_a_id = uuid4()
    parent_b_id = uuid4()
    child_a1_id = uuid4()
    child_b1_id = uuid4()
    child_a2_id = uuid4()

    parents = {
        parent_a_id: ParentChunkData(
            id=parent_a_id,
            chunk_index=0,
            content="Full parent A context covering both child snippets.",
            token_count=20,
            page_number=1,
            section_path="Architecture",
        ),
        parent_b_id: ParentChunkData(
            id=parent_b_id,
            chunk_index=1,
            content="Full parent B context.",
            token_count=10,
            page_number=3,
            section_path="Evaluation",
        ),
    }

    candidates = [
        FusedCandidate(
            chunk_id=child_a1_id,
            parent_chunk_id=parent_a_id,
            chunk_level="child",
            chunk_index=2,
            content="Best child A1 snippet",
            token_count=6,
            page_number=2,
            section_path=None,
            dense_score=0.95,
            sparse_score=0.88,
            rrf_score=0.0328,
        ),
        FusedCandidate(
            chunk_id=child_b1_id,
            parent_chunk_id=parent_b_id,
            chunk_level="child",
            chunk_index=4,
            content="Child B1 snippet",
            token_count=5,
            page_number=None,
            section_path="Evaluation > Metrics",
            dense_score=0.81,
            sparse_score=None,
            rrf_score=0.0161,
        ),
        FusedCandidate(
            chunk_id=child_a2_id,
            parent_chunk_id=parent_a_id,
            chunk_level="child",
            chunk_index=3,
            content="Lower-ranked sibling child A2",
            token_count=6,
            page_number=1,
            section_path=None,
            dense_score=0.50,
            sparse_score=0.10,
            rrf_score=0.0100,
        ),
    ]

    hydrated = hydrate_parent_child_candidates(candidates, parents)

    assert len(hydrated) == 2
    first, second = hydrated

    assert first.chunk_id == parent_a_id
    assert first.source_chunk_id == child_a1_id
    assert first.chunk_level == "parent"
    assert first.content == parents[parent_a_id].content
    assert first.matched_excerpt == "Best child A1 snippet"
    assert first.dense_score == 0.95
    assert first.sparse_score == 0.88
    assert first.rrf_score == 0.0328
    assert first.page_number == 2
    assert first.section_path == "Architecture"
    assert first.raw_rank == 1

    assert second.chunk_id == parent_b_id
    assert second.source_chunk_id == child_b1_id
    assert second.page_number == 3
    assert second.section_path == "Evaluation > Metrics"
    assert second.raw_rank == 2


def test_missing_parent_record_falls_back_to_child_safely() -> None:
    """If parent metadata is absent, the child candidate still passes through cleanly."""
    child_id = uuid4()
    missing_parent_id = uuid4()
    candidate = FusedCandidate(
        chunk_id=child_id,
        parent_chunk_id=missing_parent_id,
        chunk_level="child",
        chunk_index=5,
        content="Orphaned child text",
        token_count=5,
        page_number=1,
        section_path=None,
        dense_score=0.77,
        sparse_score=None,
        rrf_score=0.016,
    )

    hydrated = hydrate_parent_child_candidates([candidate], {})

    assert len(hydrated) == 1
    assert hydrated[0].chunk_id == child_id
    assert hydrated[0].matched_excerpt is None
    assert hydrated[0].content == "Orphaned child text"


async def test_retrieval_modes_child_rerank_and_token_budget_with_fake_session() -> None:
    """HybridRetrievalService supports sparse_only, child rerank, and token budget."""
    from collections.abc import Sequence
    from typing import Any

    from chunk_me.db.models import Chunk, DocumentIndex
    from chunk_me.services.embeddings import EmbeddingTaskType
    from chunk_me.services.reranker import RerankCandidate, RerankScore
    from chunk_me.services.retrieval import HybridRetrievalService

    doc_id = uuid4()
    index_id = uuid4()
    parent1_id = uuid4()
    parent2_id = uuid4()
    child1_id = uuid4()
    child2_id = uuid4()

    class _CountingEmbedder:
        model_name = "fake"
        dimensions = 4

        def __init__(self) -> None:
            self.query_calls = 0

        async def embed_texts(
            self,
            texts: Sequence[str],
            *,
            task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
        ) -> list[list[float]]:
            _ = task_type
            return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

        async def embed_query(self, query: str) -> list[float]:
            _ = query
            self.query_calls += 1
            return [1.0, 0.0, 0.0, 0.0]

    class _PromotingReranker:
        def __init__(self) -> None:
            self.seen_texts: list[str] = []

        async def rerank(
            self,
            query: str,
            candidates: Sequence[RerankCandidate],
            *,
            top_k: int,
        ) -> list[RerankScore]:
            _ = query
            self.seen_texts = [c.text for c in candidates]
            # Promote child2 over child1
            scores = [
                RerankScore(id=c.id, score=0.99 if c.id == str(child2_id) else 0.10)
                for c in candidates
            ]
            scores.sort(key=lambda s: s.score, reverse=True)
            return scores[:top_k]

    index_row = DocumentIndex(
        id=index_id,
        document_id=doc_id,
        config_hash="h" * 64,
        strategy="parent_child",
        config={},
        status="ready",
        total_chunks=2,
        embedded_chunks=2,
    )
    parent1 = Chunk(
        id=parent1_id,
        index_id=index_id,
        document_id=doc_id,
        chunk_level="parent",
        chunk_index=0,
        content="Parent one long text.",
        token_count=300,
        page_number=1,
        section_path="S1",
        metadata_json={},
        embedding=None,
    )
    parent2 = Chunk(
        id=parent2_id,
        index_id=index_id,
        document_id=doc_id,
        chunk_level="parent",
        chunk_index=1,
        content="Parent two long text.",
        token_count=300,
        page_number=2,
        section_path="S2",
        metadata_json={},
        embedding=None,
    )
    raw_rows = [
        {
            "chunk_id": child1_id,
            "parent_chunk_id": parent1_id,
            "chunk_level": "child",
            "chunk_index": 2,
            "content": "Child one snippet",
            "token_count": 40,
            "page_number": 1,
            "section_path": "S1",
            "dense_score": None,
            "sparse_score": 0.8,
            "rrf_score": 0.03,
        },
        {
            "chunk_id": child2_id,
            "parent_chunk_id": parent2_id,
            "chunk_level": "child",
            "chunk_index": 3,
            "content": "Child two snippet",
            "token_count": 40,
            "page_number": 2,
            "section_path": "S2",
            "dense_score": None,
            "sparse_score": 0.4,
            "rrf_score": 0.02,
        },
    ]

    class _FakeMappings:
        def all(self) -> list[dict[str, Any]]:
            return raw_rows

    class _FakeExecResult:
        def mappings(self) -> _FakeMappings:
            return _FakeMappings()

    class _FakeSession:
        def __init__(self) -> None:
            self.executed_sql: list[str] = []
            self.executed_params: list[dict[str, Any]] = []

        async def scalar(self, _stmt: Any) -> DocumentIndex:
            return index_row

        async def execute(self, stmt: Any, params: Any = None) -> _FakeExecResult:
            self.executed_sql.append(str(stmt))
            self.executed_params.append(dict(params or {}))
            return _FakeExecResult()

        async def scalars(self, _stmt: Any) -> list[Chunk]:
            return [parent1, parent2]

    embedder = _CountingEmbedder()
    reranker = _PromotingReranker()
    service = HybridRetrievalService(
        embedding_provider=embedder,
        reranker=reranker,
        min_candidates=10,
    )
    session = _FakeSession()

    # 1. sparse_only skips embed_query, reranks child text, then hydrates + enforces budget
    res_sparse = await service.retrieve(
        session,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=index_id,
        query="snippet",
        top_k=5,
        retrieval_mode="sparse_only",
        hydrate_parents=True,
        rerank_target="child",
        max_context_tokens=350,
    )
    assert embedder.query_calls == 0
    assert reranker.seen_texts == ["Child one snippet", "Child two snippet"]
    assert res_sparse.telemetry.retrieval_mode == "sparse_only"
    assert res_sparse.telemetry.hydration_enabled is True
    assert len(res_sparse.chunks) == 1  # parent2 (300 tok) kept; parent1 would hit 600 > 350
    assert res_sparse.chunks[0].chunk_id == parent2_id
    assert res_sparse.chunks[0].matched_excerpt == "Child two snippet"
    assert res_sparse.chunks[0].raw_rank == 2
    assert res_sparse.chunks[0].final_rank == 1
    assert res_sparse.telemetry.context_tokens == 300

    # 2. dense_only + hydrate_parents=False returns child chunks directly
    res_dense = await service.retrieve(
        session,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=index_id,
        query="snippet",
        top_k=5,
        retrieval_mode="dense_only",
        hydrate_parents=False,
    )
    assert embedder.query_calls == 1
    assert res_dense.telemetry.hydration_enabled is False
    assert [c.chunk_id for c in res_dense.chunks] == [child2_id, child1_id]
    assert all(c.chunk_level == "child" for c in res_dense.chunks)

    # 3. fts_mode="strict_only" disables relaxed OR fallback params
    await service.retrieve(
        session,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=index_id,
        query="exact query terms",
        top_k=5,
        retrieval_mode="sparse_only",
        fts_mode="strict_only",
    )
    last_params = session.executed_params[-1]
    assert last_params["always_or"] is False
    assert last_params["allow_or_fallback"] is False
    assert last_params["relaxed_query_text"] == ""

    # 4. Non-parent_child index reports hydration_enabled=False even when hydrate_parents=True
    index_row.strategy = "recursive"
    res_non_pc = await service.retrieve(
        session,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=index_id,
        query="exact query terms",
        top_k=5,
        retrieval_mode="sparse_only",
        hydrate_parents=True,
    )
    assert res_non_pc.telemetry.hydration_enabled is False
