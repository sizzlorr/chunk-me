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


def test_hydrate_parent_child_aggregation_modes() -> None:
    """max preserves single top child; rrf_bonus and sum aggregate multiple child hits."""
    parent_single_id = uuid4()
    parent_multi_id = uuid4()
    parents = {
        parent_single_id: ParentChunkData(
            id=parent_single_id,
            chunk_index=0,
            content="Single-hit parent",
            token_count=200,
            page_number=1,
            section_path="Intro",
        ),
        parent_multi_id: ParentChunkData(
            id=parent_multi_id,
            chunk_index=1,
            content="Multi-hit parent",
            token_count=300,
            page_number=2,
            section_path="Details",
        ),
    }
    single_child = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=parent_single_id,
        chunk_level="child",
        chunk_index=0,
        content="Best single child",
        token_count=40,
        page_number=1,
        section_path="Intro",
        dense_score=0.90,
        sparse_score=0.5,
        rrf_score=0.025,
    )
    multi_children = [
        FusedCandidate(
            chunk_id=uuid4(),
            parent_chunk_id=parent_multi_id,
            chunk_level="child",
            chunk_index=idx + 1,
            content=f"Multi child {idx}",
            token_count=40,
            page_number=2,
            section_path="Details",
            dense_score=0.85 - idx * 0.02,
            sparse_score=0.4,
            rrf_score=0.022 - idx * 0.002,
        )
        for idx in range(3)
    ]
    candidates = [single_child, *multi_children]

    # 1. max: single_parent stays #1; multi_parent records matched_child_count=3 & best excerpt
    res_max = hydrate_parent_child_candidates(
        candidates, parents, parent_score_aggregation="max", rrf_k=60
    )
    assert [c.chunk_id for c in res_max] == [parent_single_id, parent_multi_id]
    assert res_max[0].matched_child_count == 1
    assert res_max[1].matched_child_count == 3
    assert res_max[1].matched_excerpt == "Multi child 0"
    assert res_max[1].raw_rank == 2

    # 2. rrf_bonus: multi_parent gets 0.5/(60+3) + 0.5/(60+4) > 0.025 -> promoted to #1
    res_bonus = hydrate_parent_child_candidates(
        candidates, parents, parent_score_aggregation="rrf_bonus", rrf_k=60
    )
    assert [c.chunk_id for c in res_bonus] == [parent_multi_id, parent_single_id]
    assert res_bonus[0].raw_rank == 1
    assert res_bonus[0].matched_child_count == 3
    assert res_bonus[0].matched_excerpt == "Multi child 0"
    assert res_bonus[0].rrf_score > res_bonus[1].rrf_score

    # 3. sum: sums all 3 child RRF scores (0.022 + 0.020 + 0.018 = 0.060) -> promoted to #1
    res_sum = hydrate_parent_child_candidates(
        candidates, parents, parent_score_aggregation="sum", rrf_k=60
    )
    assert [c.chunk_id for c in res_sum] == [parent_multi_id, parent_single_id]
    assert round(res_sum[0].rrf_score, 6) == 0.06
    assert res_sum[0].raw_rank == 1


async def test_child_rerank_aggregation_modes_contrast_max_rrf_bonus_and_sum() -> None:
    """Child-rerank aggregation contrasts MaxP, damped RRF Bonus, and noisy SumP."""
    from collections.abc import Sequence
    from types import SimpleNamespace
    from typing import Any

    from chunk_me.db.models import Chunk, DocumentIndex
    from chunk_me.services.reranker import RerankCandidate, RerankScore
    from chunk_me.services.retrieval import HybridRetrievalService

    doc_id = uuid4()
    index_id = uuid4()
    p_single_id = uuid4()
    p_multi_id = uuid4()
    p_noisy_id = uuid4()

    c_single_id = uuid4()
    c_multi_ids = [uuid4(), uuid4(), uuid4()]
    c_noisy_ids = [uuid4(), uuid4(), uuid4(), uuid4()]

    index_row = DocumentIndex(
        id=index_id,
        document_id=doc_id,
        config_hash="hash-pc-agg",
        strategy="parent_child",
        config={"strategy": "parent_child", "parent_chunk_size": 800, "child_chunk_size": 150},
        status="ready",
        total_chunks=11,
        embedded_chunks=11,
    )

    def _make_parent(pid: Any, idx: int, label: str) -> Chunk:
        return Chunk(
            id=pid,
            index_id=index_id,
            document_id=doc_id,
            chunk_level="parent",
            chunk_index=idx,
            content=f"Parent {label}",
            token_count=200,
            page_number=idx + 1,
            section_path=label,
            metadata_json={},
            embedding=None,
        )

    parents_list = [
        _make_parent(p_single_id, 0, "SingleStrong"),
        _make_parent(p_multi_id, 1, "MultiStrong"),
        _make_parent(p_noisy_id, 2, "MultiNoisy"),
    ]

    def _row(cid: Any, pid: Any, idx: int, text: str, rrf: float) -> dict[str, Any]:
        return {
            "chunk_id": cid,
            "parent_chunk_id": pid,
            "chunk_level": "child",
            "chunk_index": idx,
            "content": text,
            "token_count": 40,
            "page_number": 1,
            "section_path": "S",
            "dense_score": None,
            "sparse_score": 0.5,
            "rrf_score": rrf,
        }

    raw_rows = [
        _row(c_single_id, p_single_id, 10, "Single child best", 0.030),
        _row(c_multi_ids[0], p_multi_id, 11, "Multi child primary", 0.025),
        _row(c_multi_ids[1], p_multi_id, 12, "Multi child second", 0.024),
        _row(c_multi_ids[2], p_multi_id, 13, "Multi child third", 0.023),
        _row(c_noisy_ids[0], p_noisy_id, 14, "Noisy child 0", 0.020),
        _row(c_noisy_ids[1], p_noisy_id, 15, "Noisy child 1", 0.019),
        _row(c_noisy_ids[2], p_noisy_id, 16, "Noisy child 2", 0.018),
        _row(c_noisy_ids[3], p_noisy_id, 17, "Noisy child 3", 0.017),
    ]

    scores_by_id = {
        str(c_single_id): 0.80,
        str(c_multi_ids[0]): 0.72,
        str(c_multi_ids[1]): 0.68,
        str(c_multi_ids[2]): 0.62,
        str(c_noisy_ids[0]): 0.25,
        str(c_noisy_ids[1]): 0.22,
        str(c_noisy_ids[2]): 0.20,
        str(c_noisy_ids[3]): 0.18,
    }

    class _ScoredReranker:
        model_name = "stub-reranker"
        max_length = 512

        async def rerank(
            self,
            query: str,
            candidates: Sequence[RerankCandidate],
            *,
            top_k: int,
        ) -> list[RerankScore]:
            _ = query
            ranked = sorted(
                (RerankScore(id=c.id, score=scores_by_id[c.id]) for c in candidates),
                key=lambda r: -r.score,
            )
            return ranked[:top_k]

    class _Session:
        async def scalar(self, _stmt: Any) -> DocumentIndex:
            return index_row

        async def execute(self, _stmt: Any, _params: Any = None) -> Any:
            return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: raw_rows))

        async def scalars(self, _stmt: Any) -> list[Chunk]:
            return parents_list

    embedder = SimpleNamespace(model_name="dummy", dimensions=768)
    service = HybridRetrievalService(
        embedding_provider=embedder,
        reranker=_ScoredReranker(),
        min_candidates=10,
    )
    session = _Session()

    # 1. max: SingleStrong (0.80) > MultiStrong (0.72) > MultiNoisy (0.25)
    res_max = await service.retrieve(
        session,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=index_id,
        query="synthesis query",
        top_k=3,
        retrieval_mode="sparse_only",
        hydrate_parents=True,
        rerank_target="child",
        parent_score_aggregation="max",
    )
    assert [c.chunk_id for c in res_max.chunks] == [p_single_id, p_multi_id, p_noisy_id]
    assert res_max.chunks[1].matched_child_count == 3
    assert res_max.chunks[1].matched_excerpt == "Multi child primary"

    # 2. rrf_bonus: MultiStrong (~0.874) beats SingleStrong (0.80); MultiNoisy (~0.301) stays last
    res_bonus = await service.retrieve(
        session,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=index_id,
        query="synthesis query",
        top_k=3,
        retrieval_mode="sparse_only",
        hydrate_parents=True,
        rerank_target="child",
        parent_score_aggregation="rrf_bonus",
    )
    assert [c.chunk_id for c in res_bonus.chunks] == [p_multi_id, p_single_id, p_noisy_id]
    assert res_bonus.chunks[0].rerank_score is not None
    assert res_bonus.chunks[0].rerank_score > 0.80
    assert res_bonus.chunks[0].source_chunk_id == c_multi_ids[0]
    assert res_bonus.chunks[0].matched_excerpt == "Multi child primary"
    assert res_bonus.chunks[0].matched_child_count == 3
    assert res_bonus.chunks[2].rerank_score is not None
    assert res_bonus.chunks[2].rerank_score < 0.35

    # 3. sum: MultiStrong (2.02), MultiNoisy (0.85) > SingleStrong (0.80) — noisy inflation
    res_sum = await service.retrieve(
        session,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=index_id,
        query="synthesis query",
        top_k=3,
        retrieval_mode="sparse_only",
        hydrate_parents=True,
        rerank_target="child",
        parent_score_aggregation="sum",
    )
    assert [c.chunk_id for c in res_sum.chunks] == [p_multi_id, p_noisy_id, p_single_id]
    assert res_sum.chunks[1].rerank_score == 0.85
