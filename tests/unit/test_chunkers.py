"""Unit tests for all four polymorphic chunking strategies and factory."""

import itertools
from collections.abc import Sequence

import pytest

from chunk_me.schemas.chunking import (
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers import (
    MarkdownHeaderChunker,
    ParentChildChunker,
    RecursiveCharacterChunker,
    SemanticChunker,
    count_tokens,
    create_chunker,
)
from chunk_me.services.embeddings import EmbeddingTaskType


class _FakeEmbeddingProvider:
    """Deterministic embedding stub differentiating topic A vs topic B sentences."""

    @property
    def model_name(self) -> str:
        return "fake-emb"

    @property
    def dimensions(self) -> int:
        return 4

    async def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        _ = task_type
        vectors: list[list[float]] = []
        for item in texts:
            lowered = item.lower()
            if "database" in lowered or "postgres" in lowered or "vector" in lowered:
                vectors.append([1.0, 0.0, 0.0, 0.0])
            else:
                vectors.append([0.0, 1.0, 0.0, 0.0])
        return vectors

    async def embed_query(self, query: str) -> list[float]:
        return (await self.embed_texts([query], task_type="RETRIEVAL_QUERY"))[0]


async def test_recursive_chunker_respects_limits_overlap_and_pages() -> None:
    """RecursiveCharacterChunker bounds tokens, overlaps spans, and assigns page numbers."""
    page1 = " ".join(f"alpha{i}" for i in range(45))
    page2 = " ".join(f"beta{i}" for i in range(45))
    full_text = f"{page1}\n\n{page2}"
    page_map = [
        PageSpan(page_number=1, start_char=0, end_char=len(page1)),
        PageSpan(page_number=2, start_char=len(page1) + 2, end_char=len(full_text)),
    ]

    chunker = RecursiveCharacterChunker(
        RecursiveConfig(chunk_size=40, chunk_overlap=10, separators=["\n\n", "\n", " ", ""])
    )
    drafts = await chunker.chunk(full_text, page_map=page_map)

    assert len(drafts) >= 3
    assert all(d.chunk_level == "standard" for d in drafts)
    assert all(1 <= d.token_count <= 40 for d in drafts)
    assert [d.chunk_index for d in drafts] == list(range(len(drafts)))
    assert drafts[0].page_number == 1
    assert drafts[-1].page_number == 2
    assert any(d.start_char < prev.end_char for prev, d in itertools.pairwise(drafts))


async def test_recursive_chunker_handles_unbroken_token_stream() -> None:
    """RecursiveCharacterChunker falls back cleanly to token slices on unbroken strings."""
    long_word = "x" * 600
    chunker = RecursiveCharacterChunker(
        RecursiveConfig(chunk_size=32, chunk_overlap=4, separators=["\n\n", " ", ""])
    )
    drafts = await chunker.chunk(long_word)

    assert len(drafts) >= 2
    assert all(1 <= d.token_count <= 32 for d in drafts)


async def test_parent_child_chunker_links_children_to_parents() -> None:
    """ParentChildChunker emits parents first, then linked children with document offsets."""
    paragraph = " ".join(f"sentence{i}." for i in range(80))
    text = f"{paragraph}\n\n{paragraph}"
    page_map = [
        PageSpan(page_number=1, start_char=0, end_char=len(paragraph)),
        PageSpan(page_number=2, start_char=len(paragraph) + 2, end_char=len(text)),
    ]

    chunker = ParentChildChunker(
        ParentChildConfig(parent_chunk_size=120, child_chunk_size=40, child_overlap=8)
    )
    drafts = await chunker.chunk(text, page_map=page_map)

    parents = [d for d in drafts if d.chunk_level == "parent"]
    children = [d for d in drafts if d.chunk_level == "child"]

    assert len(parents) >= 2
    assert len(children) > len(parents)
    assert [d.chunk_index for d in drafts] == list(range(len(drafts)))
    parent_indices = {p.chunk_index for p in parents}
    for child in children:
        assert child.parent_temp_index in parent_indices
        parent = parents[child.parent_temp_index]
        assert parent.start_char <= child.start_char <= child.end_char <= parent.end_char
        assert text[child.start_char : child.end_char] == child.content
        assert child.page_number in {1, 2}


async def test_semantic_chunker_splits_at_topic_shift_and_merges_small() -> None:
    """SemanticChunker detects orthogonal embedding shifts and respects min_chunk_size."""
    text = (
        "Postgres stores relational tables cleanly. "
        "Pgvector adds fast HNSW vector indexing in Postgres. "
        "Database queries run quickly with proper indexes. "
        "Sourdough bread requires flour water and wild starter. "
        "Baking loaves at high heat creates a crisp crust. "
        "Cooling bread before slicing preserves crumb structure."
    )
    provider = _FakeEmbeddingProvider()
    chunker = SemanticChunker(
        SemanticConfig(breakpoint_threshold=0.75, min_chunk_size=16),
        embedding_provider=provider,
    )
    drafts = await chunker.chunk(text)

    assert len(drafts) == 2
    assert "Postgres" in drafts[0].content
    assert "Sourdough" in drafts[1].content
    assert all(d.token_count >= 16 for d in drafts)


async def test_semantic_chunker_handles_uniform_sentences_and_empty_text() -> None:
    """SemanticChunker avoids spurious splits when adjacent distances are identical."""
    provider = _FakeEmbeddingProvider()
    chunker = SemanticChunker(
        SemanticConfig(breakpoint_threshold=0.75, min_chunk_size=16),
        embedding_provider=provider,
    )
    assert await chunker.chunk("   \n ") == []

    uniform = (
        "Postgres handles transactions reliably. "
        "Database backups protect critical records. "
        "Vector indexes accelerate similarity lookup."
    )
    drafts = await chunker.chunk(uniform)
    assert len(drafts) == 1


async def test_semantic_chunker_groups_large_document_sentences_into_windows() -> None:
    """Large documents (>80 sentences) group probe sentences into windows to cut API calls."""
    postgres_block = [
        f"Postgres relational table {i} accelerates vector queries cleanly." for i in range(9)
    ]
    baking_block = [
        f"Sourdough loaf {i} ferments slowly inside a hot Dutch oven." for i in range(9)
    ]
    text = " ".join(postgres_block + baking_block)

    class _CountingEmbeddingProvider(_FakeEmbeddingProvider):
        def __init__(self) -> None:
            self.embedded_count = 0

        async def embed_texts(
            self,
            texts: Sequence[str],
            *,
            task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
        ) -> list[list[float]]:
            self.embedded_count += len(texts)
            return await super().embed_texts(texts, task_type=task_type)

    provider = _CountingEmbeddingProvider()
    chunker = SemanticChunker(
        SemanticConfig(breakpoint_threshold=0.75, min_chunk_size=32, probe_window_threshold=6),
        embedding_provider=provider,
    )
    drafts = await chunker.chunk(text)

    assert provider.embedded_count < 18
    assert len(drafts) >= 2
    assert all(text[d.start_char : d.end_char] == d.content for d in drafts)

    # Setting probe_window_threshold=0 disables coalescing and embeds every sentence.
    exact_provider = _CountingEmbeddingProvider()
    exact_chunker = SemanticChunker(
        SemanticConfig(
            breakpoint_threshold=0.75,
            min_chunk_size=32,
            probe_window_threshold=0,
        ),
        embedding_provider=exact_provider,
    )
    exact_drafts = await exact_chunker.chunk(text)
    assert exact_provider.embedded_count == 18
    assert len(exact_drafts) >= 2

    # Custom probe_window_tokens controls window granularity when threshold is active.
    small_window_provider = _CountingEmbeddingProvider()
    small_window_chunker = SemanticChunker(
        SemanticConfig(
            breakpoint_threshold=0.75,
            min_chunk_size=32,
            probe_window_threshold=6,
            probe_window_tokens=24,
        ),
        embedding_provider=small_window_provider,
    )
    await small_window_chunker.chunk(text)
    assert small_window_provider.embedded_count > provider.embedded_count


async def test_markdown_chunker_tracks_hierarchy_fences_and_max_size() -> None:
    """MarkdownHeaderChunker builds section_path, ignores fenced #, and caps chunk size."""
    md_text = (
        "# System Guide\n"
        "Intro paragraph.\n\n"
        "## Setup\n"
        "```bash\n"
        "# This is a bash comment, NOT a markdown header\n"
        "echo hello\n"
        "```\n\n"
        "### Details\n" + " ".join(f"word{i}" for i in range(120))
    )
    chunker = MarkdownHeaderChunker(
        MarkdownConfig(
            headers_to_split_on=["#", "##", "###"],
            max_chunk_size=64,
            strip_headers=True,
        )
    )
    drafts = await chunker.chunk(md_text)

    assert drafts[0].section_path == "System Guide"
    assert drafts[0].content == "Intro paragraph."
    assert drafts[1].section_path == "System Guide > Setup"
    assert "# This is a bash comment" in drafts[1].content

    detail_chunks = [d for d in drafts if d.section_path == "System Guide > Setup > Details"]
    assert len(detail_chunks) >= 2
    assert all(count_tokens(d.content) <= 64 for d in detail_chunks)
    assert not any(d.content.startswith("### Details") for d in detail_chunks)


async def test_markdown_chunker_eliminates_orphan_headers_and_preserves_hierarchy() -> None:
    """MarkdownHeaderChunker merges empty ancestor headers forward and drops orphan headers."""
    md_text = (
        "## Empty Sibling\n\n"
        "## Commercial Work Experience\n\n"
        "### Trinetix\n"
        "Built full-stack TypeScript and Python backend services.\n\n"
        "## Empty Trailing Header\n"
    )
    chunker = MarkdownHeaderChunker(
        MarkdownConfig(
            headers_to_split_on=["#", "##", "###"],
            max_chunk_size=512,
            strip_headers=False,
        )
    )
    drafts = await chunker.chunk(md_text)

    assert len(drafts) == 1
    assert drafts[0].section_path == "Commercial Work Experience > Trinetix"
    assert drafts[0].content.startswith("## Commercial Work Experience")
    assert "### Trinetix" in drafts[0].content
    assert "Built full-stack TypeScript and Python backend services." in drafts[0].content
    assert "Empty Sibling" not in drafts[0].content
    assert "Empty Trailing Header" not in drafts[0].content


async def test_markdown_chunker_oversized_section_adds_overlap_and_breadcrumbs() -> None:
    """Oversized section sub-splits honor repeat_section_header and explicit chunk_overlap."""
    body = " ".join(f"experienceword{i}" for i in range(140))
    md_text = f"## Commercial Work Experience\n\n{body}\n"

    # Baseline default: repeat_section_header=False omits [section_path]\n, uses default overlap.
    baseline_chunker = MarkdownHeaderChunker(
        MarkdownConfig(
            headers_to_split_on=["#", "##", "###"],
            max_chunk_size=64,
            strip_headers=False,
        )
    )
    baseline_drafts = await baseline_chunker.chunk(md_text)
    assert len(baseline_drafts) >= 3
    assert all(count_tokens(d.content) <= 64 for d in baseline_drafts)
    assert all(d.section_path == "Commercial Work Experience" for d in baseline_drafts)
    assert baseline_drafts[0].content.startswith("## Commercial Work Experience")
    assert not any(d.content.startswith("[Commercial Work Experience]") for d in baseline_drafts)
    assert all(d.start_char < prev.end_char for prev, d in itertools.pairwise(baseline_drafts))

    # Opt-in repeat_section_header=True prepends [section_path]\n to continuation sub-chunks.
    repeat_chunker = MarkdownHeaderChunker(
        MarkdownConfig(
            headers_to_split_on=["#", "##", "###"],
            max_chunk_size=64,
            strip_headers=False,
            repeat_section_header=True,
        )
    )
    repeat_drafts = await repeat_chunker.chunk(md_text)
    assert repeat_drafts[0].content.startswith("## Commercial Work Experience")
    assert not repeat_drafts[0].content.startswith("[Commercial Work Experience]")
    assert all(d.content.startswith("[Commercial Work Experience]\n") for d in repeat_drafts[1:])

    # Explicit chunk_overlap=0 disables sub-split overlap.
    no_overlap_chunker = MarkdownHeaderChunker(
        MarkdownConfig(
            headers_to_split_on=["#", "##", "###"],
            max_chunk_size=64,
            strip_headers=False,
            chunk_overlap=0,
        )
    )
    no_overlap_drafts = await no_overlap_chunker.chunk(md_text)
    assert len(no_overlap_drafts) >= 3
    assert all(d.start_char >= prev.end_char for prev, d in itertools.pairwise(no_overlap_drafts))


def test_chunker_factory_dispatches_and_validates_dependencies() -> None:
    """create_chunker dispatches each variant and requires embedding_provider for semantic."""
    assert isinstance(create_chunker(RecursiveConfig()), RecursiveCharacterChunker)
    assert isinstance(create_chunker(ParentChildConfig()), ParentChildChunker)
    assert isinstance(create_chunker(MarkdownConfig()), MarkdownHeaderChunker)

    with pytest.raises(ValueError, match="embedding_provider"):
        create_chunker(SemanticConfig())

    semantic = create_chunker(SemanticConfig(), embedding_provider=_FakeEmbeddingProvider())
    assert isinstance(semantic, SemanticChunker)


async def test_parent_child_parent_overlap_and_semantic_max_chunk_size() -> None:
    """ParentChildChunker honors parent_overlap and SemanticChunker caps oversized groups."""
    text = " ".join(f"word{i}" for i in range(180))
    pc = ParentChildChunker(
        ParentChildConfig(
            parent_chunk_size=80,
            parent_overlap=20,
            child_chunk_size=32,
            child_overlap=4,
        )
    )
    pc_drafts = await pc.chunk(text)
    parents = [d for d in pc_drafts if d.chunk_level == "parent"]
    assert len(parents) >= 2
    assert parents[1].start_char < parents[0].end_char

    uniform_long = " ".join(f"Postgres table {i} stores vectors cleanly." for i in range(60))
    sem = SemanticChunker(
        SemanticConfig(breakpoint_threshold=0.75, min_chunk_size=16, max_chunk_size=64),
        embedding_provider=_FakeEmbeddingProvider(),
    )
    sem_drafts = await sem.chunk(uniform_long)
    assert len(sem_drafts) >= 2
    assert all(d.token_count <= 64 for d in sem_drafts)

    sem_no_overlap = SemanticChunker(
        SemanticConfig(
            breakpoint_threshold=0.75,
            min_chunk_size=16,
            max_chunk_size=64,
            chunk_overlap=0,
        ),
        embedding_provider=_FakeEmbeddingProvider(),
    )
    sem_no_overlap_drafts = await sem_no_overlap.chunk(uniform_long)
    assert len(sem_no_overlap_drafts) >= 2
    assert all(
        d.start_char >= prev.end_char for prev, d in itertools.pairwise(sem_no_overlap_drafts)
    )

    # Single coalesced window still respects max_chunk_size and chunk_overlap
    single_window_text = " ".join(f"Postgres query {i} runs fast." for i in range(30))
    sem_single_window = SemanticChunker(
        SemanticConfig(
            breakpoint_threshold=0.75,
            min_chunk_size=16,
            max_chunk_size=64,
            probe_window_threshold=1,
            probe_window_tokens=512,
            chunk_overlap=0,
        ),
        embedding_provider=_FakeEmbeddingProvider(),
    )
    single_window_drafts = await sem_single_window.chunk(single_window_text)
    assert len(single_window_drafts) >= 2
    assert all(d.token_count <= 64 for d in single_window_drafts)
    assert all(
        d.start_char >= prev.end_char for prev, d in itertools.pairwise(single_window_drafts)
    )


async def test_indexing_contextual_prefix_enriches_chunks_before_embedding() -> None:
    """IndexingService prepends document and section prefix when contextual_prefix=True."""
    from contextlib import asynccontextmanager
    from typing import Any
    from uuid import uuid4

    from chunk_me.db.models import Chunk, Document, DocumentIndex
    from chunk_me.services.indexing import IndexingService

    doc_id = uuid4()
    index_id = uuid4()
    doc_row = Document(
        id=doc_id,
        session_id="s1",
        is_demo=False,
        filename="guide.md",
        content_type="text/markdown",
        byte_size=128,
        sha256="a" * 64,
        raw_text="# Intro\n\nHybrid search blends dense and sparse signals.",
        page_map=[],
    )
    idx_row = DocumentIndex(
        id=index_id,
        document_id=doc_id,
        config_hash="h" * 64,
        strategy="markdown",
        config=MarkdownConfig(contextual_prefix=True).model_dump(mode="json"),
        status="pending",
        total_chunks=0,
        embedded_chunks=0,
    )
    added_chunks: list[Chunk] = []

    class _FakeSession:
        async def get(self, model: Any, key: Any) -> Any:
            if model is DocumentIndex and key == index_id:
                return idx_row
            if model is Document and key == doc_id:
                return doc_row
            return None

        def add_all(self, rows: list[Any]) -> None:
            added_chunks.extend(r for r in rows if isinstance(r, Chunk))

        async def flush(self) -> None:
            return None

        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    @asynccontextmanager
    async def _factory() -> Any:
        yield _FakeSession()

    service = IndexingService(_factory, _FakeEmbeddingProvider())  # type: ignore[arg-type]
    await service.process_index(index_id=index_id)

    assert len(added_chunks) == 1
    assert added_chunks[0].content.startswith("[Document: guide.md | Section: Intro]\n")
    assert idx_row.status == "ready"
