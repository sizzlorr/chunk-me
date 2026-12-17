"""Unit tests for dot-leader normalization, page-split table stitching, and KV chunking."""

from chunk_me.schemas.chunking import (
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers import create_chunker
from chunk_me.services.embeddings import EmbeddingTaskType
from chunk_me.services.table_compressor import (
    chunk_with_kv_tables,
    compress_markdown_tables,
    count_dot_leader_stats,
    normalize_dot_leaders,
    split_kv_table_rows,
)


class _DummySemanticEmbeddingProvider:
    @property
    def model_name(self) -> str:
        return "gemini-embedding-001"

    @property
    def dimensions(self) -> int:
        return 768

    async def embed_texts(
        self,
        texts: list[str] | tuple[str, ...],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        _ = task_type
        return [[1.0 if i % 2 == 0 else 0.0] + [0.0] * 767 for i, _ in enumerate(texts)]

    async def embed_query(self, query: str) -> list[float]:
        _ = query
        return [1.0] + [0.0] * 767


def test_normalize_dot_leaders_collapses_leaders_and_preserves_ellipses_decimals_code() -> None:
    """Dot-leader normalization collapses runs >= 4 dots while keeping ellipses/decimals/code."""
    p1 = (
        "Health care . . . . . . . . 45.2  3.14159\n"
        "Couriers and messengers........-12.4  1.2.3.4\n"
        "Wait... this ellipsis stays intact."
    )
    p2 = (
        "```python\n"
        "# Keep code unchanged: x = 'a . . . . . b'\n"
        "val = 4.0\n"
        "```\n"
        "Final row . . . . . 9.8"
    )
    raw = f"{p1}\n\n{p2}"
    spans = [
        PageSpan(page_number=1, start_char=0, end_char=len(p1)),
        PageSpan(page_number=2, start_char=len(p1) + 2, end_char=len(raw)),
    ]

    line_count, ratio = count_dot_leader_stats(raw)
    assert line_count == 3
    assert ratio > 0.05

    normalized, new_spans = normalize_dot_leaders(raw, spans)
    assert "Health care | 45.2  3.14159" in normalized
    assert "Couriers and messengers | -12.4  1.2.3.4" in normalized
    assert "Wait... this ellipsis stays intact." in normalized
    assert "# Keep code unchanged: x = 'a . . . . . b'" in normalized
    assert "Final row | 9.8" in normalized
    assert len(new_spans) == 2
    assert new_spans[1].end_char == len(normalized)
    assert new_spans[0].end_char < new_spans[1].start_char


def test_compress_markdown_tables_stitches_page_splits_and_resolves_captions() -> None:
    """Page-split pipe tables stitch seamlessly, drop duplicate headers, and resolve captions."""
    page1 = (
        "## Hardware Interface\n\n"
        "**Table 1: GPIO Pinout**\n"
        "| Pin | Function | Voltage |\n"
        "| :--- | :--- | :--- |\n"
        "| GP0 | UART0_TX | 3.3V |\n"
        "| GP1 | UART0_RX | |"
    )
    page2 = (
        "| Pin | Function | Voltage |\n"
        "| :--- | :--- | :--- |\n"
        "| GP2 | I2C1_SDA | 3.3V |\n\n"
        "### Summary\n\n"
        "End notes."
    )
    raw = f"{page1}\n\n{page2}"
    spans = [
        PageSpan(page_number=1, start_char=0, end_char=len(page1)),
        PageSpan(page_number=2, start_char=len(page1) + 2, end_char=len(raw)),
    ]

    compressed = compress_markdown_tables(raw, spans)
    assert len(compressed.table_segments) == 1
    seg = compressed.table_segments[0]
    assert seg.caption == "Table 1: GPIO Pinout"
    assert seg.section_path == "Hardware Interface"
    assert seg.header_line == "Table: Table 1: GPIO Pinout"
    assert seg.row_lines == [
        "- Pin: GP0 | Function: UART0_TX | Voltage: 3.3V",
        "- Pin: GP1 | Function: UART0_RX",
        "- Pin: GP2 | Function: I2C1_SDA | Voltage: 3.3V",
    ]
    assert "| GP0 | UART0_TX | 3.3V |" in seg.raw_table_markdown
    assert "| GP2 | I2C1_SDA | 3.3V |" in seg.raw_table_markdown
    assert "Table: Table 1: GPIO Pinout" in compressed.text
    assert "End notes." in compressed.text


def test_split_kv_table_rows_never_splits_mid_row_and_repeats_header() -> None:
    """Large KV tables split strictly on row boundaries with repeated Table: headers."""
    header = "Table: Register Map"
    rows = [f"- Offset: 0x{i:02x} | Name: REG_{i} | Access: RW | Reset: 0x0000" for i in range(12)]
    chunks = split_kv_table_rows(header, rows, max_tokens=45)

    assert len(chunks) >= 3
    for chunk in chunks:
        lines = chunk.splitlines()
        assert lines[0] == header
        assert all(line.startswith("- Offset:") for line in lines[1:])
    assert sum(len(c.splitlines()) - 1 for c in chunks) == len(rows)


async def test_chunk_with_kv_tables_supports_all_four_strategies() -> None:
    """All 4 chunking strategies preserve KV tables, row boundaries, and raw_table_markdown."""
    doc = (
        "# Section A\n\n"
        "Introductory prose sentence explaining the table below.\n\n"
        "**Pin Map**\n"
        "| Pin | Signal | Notes |\n"
        "| :--- | :--- | :--- |\n"
        + "\n".join(
            f"| GP{i} | SIG_{i} | Detailed electrical characteristic line number {i} |"
            for i in range(10)
        )
        + "\n\nClosing prose paragraph."
    )
    compressed = compress_markdown_tables(doc)

    # 1. Parent-Child
    pc_cfg = ParentChildConfig(
        parent_chunk_size=140,
        child_chunk_size=60,
        child_overlap=10,
        table_format="key_value",
    )
    pc_drafts = await chunk_with_kv_tables(
        compressed, config=pc_cfg, chunker=create_chunker(pc_cfg)
    )
    pc_parents = [d for d in pc_drafts if d.chunk_level == "parent"]
    pc_children = [d for d in pc_drafts if d.chunk_level == "child"]
    assert any(d.metadata.get("raw_table_markdown") for d in pc_parents)
    assert any(d.metadata.get("raw_table_markdown") for d in pc_children)
    assert all(
        c.parent_temp_index is not None and 0 <= c.parent_temp_index < len(pc_parents)
        for c in pc_children
    )
    table_children = [c for c in pc_children if c.content.startswith("Table: Pin Map")]
    assert len(table_children) >= 2

    # 2. Recursive, Markdown, Semantic
    for cfg in (
        RecursiveConfig(chunk_size=64, chunk_overlap=8, table_format="key_value"),
        MarkdownConfig(max_chunk_size=64, table_format="key_value"),
        SemanticConfig(min_chunk_size=32, max_chunk_size=64, table_format="key_value"),
    ):
        chunker = create_chunker(
            cfg,
            embedding_provider=_DummySemanticEmbeddingProvider(),  # type: ignore[arg-type]
        )
        drafts = await chunk_with_kv_tables(compressed, config=cfg, chunker=chunker)
        table_drafts = [d for d in drafts if d.metadata.get("raw_table_markdown")]
        assert len(table_drafts) >= 2
        assert all(d.content.startswith("Table: Pin Map\n- Pin:") for d in table_drafts)
        assert [d.chunk_index for d in drafts] == list(range(len(drafts)))


def test_normalize_dot_leaders_and_kv_tables_preserve_pipe_columns_and_page_end_spans() -> None:
    """Dot-leader pass keeps pipe columns, tilde fences, and exact PageSpan ends intact."""
    page1 = (
        "~~~\n"
        "keep_tilde = 'a . . . . . b'\n"
        "~~~\n\n"
        "| Industry | Rate |\n"
        "| :--- | ---: |\n"
        "| Health care . . . . . | 45.2 |\n"
        "Final summary row . . . . . 9.8"
    )
    page2 = "| Couriers . . . . . | -12.4 |"
    raw = f"{page1}\n\n{page2}"
    spans = [
        PageSpan(page_number=1, start_char=0, end_char=len(page1)),
        PageSpan(page_number=2, start_char=len(page1) + 2, end_char=len(raw)),
    ]

    normalized, new_spans = normalize_dot_leaders(raw, spans)
    assert "keep_tilde = 'a . . . . . b'" in normalized
    assert "| Health care | 45.2 |" in normalized
    assert "| Couriers | -12.4 |" in normalized
    assert normalized[new_spans[0].start_char : new_spans[0].end_char].endswith(
        "Final summary row | 9.8"
    )
    assert not normalized[new_spans[0].start_char : new_spans[0].end_char].endswith("\n")

    table_only = (
        "## BLS Table\n\n"
        "| Industry | Rate |\n"
        "| :--- | ---: |\n"
        "| Health care . . . . . | 45.2 |\n"
        "| Couriers . . . . . | -12.4 |"
    )
    norm_tbl, _ = normalize_dot_leaders(table_only)
    compressed = compress_markdown_tables(norm_tbl)
    assert len(compressed.table_segments) == 1
    assert compressed.table_segments[0].row_lines == [
        "- Industry: Health care | Rate: 45.2",
        "- Industry: Couriers | Rate: -12.4",
    ]


def test_compress_tables_keeps_same_page_separate_and_stitches_headerless_split() -> None:
    """Same-page or unpaginated tables stay separate; headerless page-split continuations stitch."""
    same_page = "| A | B |\n| :--- | :--- |\n| 1 | 2 |\n\n| A | B |\n| :--- | :--- |\n| 3 | 4 |"
    assert len(compress_markdown_tables(same_page).table_segments) == 2

    single_page_span = [PageSpan(page_number=1, start_char=0, end_char=len(same_page))]
    assert len(compress_markdown_tables(same_page, single_page_span).table_segments) == 2

    p1 = "| Pin | Function |\n| :--- | :--- |\n| GP0 | UART0_TX |"
    p2 = "| GP1 | UART0_RX |"
    split_raw = f"{p1}\n\n{p2}"
    split_spans = [
        PageSpan(page_number=1, start_char=0, end_char=len(p1)),
        PageSpan(page_number=2, start_char=len(p1) + 2, end_char=len(split_raw)),
    ]
    stitched = compress_markdown_tables(split_raw, split_spans)
    assert len(stitched.table_segments) == 1
    assert stitched.table_segments[0].row_lines == [
        "- Pin: GP0 | Function: UART0_TX",
        "- Pin: GP1 | Function: UART0_RX",
    ]


def test_split_kv_table_rows_makes_progress_on_oversized_single_row() -> None:
    """A single row exceeding max_tokens still emits cleanly without infinite loops."""
    header = "Table: Wide Spec"
    wide_row = "- Description: " + ("long_electrical_parameter_value " * 30)
    chunks = split_kv_table_rows(header, [wide_row, "- Pin: GP0"], max_tokens=20)
    assert len(chunks) == 2
    assert chunks[0].startswith(f"{header}\n- Description:")
    assert chunks[1] == f"{header}\n- Pin: GP0"


async def test_markdown_chunker_with_kv_tables_preserves_post_table_section_paths() -> None:
    """Prose and sub-headings following a KV table inherit the active ATX section hierarchy."""
    doc = (
        "# Hardware\n\n"
        "## Pinout\n\n"
        "| Pin | Role |\n"
        "| :--- | :--- |\n"
        "| GP0 | UART0_TX |\n\n"
        "Notes on GP0 electrical drive.\n\n"
        "### Pull-up Resistors\n\n"
        "Internal 50k pull-ups are configurable."
    )
    compressed = compress_markdown_tables(doc)
    cfg = MarkdownConfig(max_chunk_size=128, table_format="key_value")
    drafts = await chunk_with_kv_tables(compressed, config=cfg, chunker=create_chunker(cfg))

    gp0_notes = next(d for d in drafts if "Notes on GP0 electrical drive." in d.content)
    pullup_chunk = next(d for d in drafts if "Internal 50k pull-ups" in d.content)
    assert gp0_notes.section_path == "Hardware > Pinout"
    assert pullup_chunk.section_path == "Hardware > Pinout > Pull-up Resistors"
