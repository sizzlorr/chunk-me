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
