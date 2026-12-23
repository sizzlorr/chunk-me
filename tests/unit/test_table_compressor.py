"""Unit tests for dot-leader normalization, page-split table stitching, and KV chunking."""

from chunk_me.schemas.chunking import (
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers import chunk_with_kv_tables, create_chunker, split_kv_table_rows
from chunk_me.services.embeddings import EmbeddingTaskType
from chunk_me.services.table_compressor import (
    _ParsedPipeTable,
    _validate_kv_table,
    compress_markdown_tables,
    count_dot_leader_stats,
    normalize_dot_leaders,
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


def test_compress_markdown_tables_flattens_two_row_headers_and_strips_html_artifacts() -> None:
    """Two-row merged PDF headers flatten into semantic keys without <br>, <sup>, or ColN."""
    doc = (
        "#### **HOUSEHOLD DATA**\n\n"
        "#### **Table A-5. Employment status by veteran status and sex** "
        "<mark>[</mark> Numbers in thousands <mark>]</mark>\n\n"
        "||Total<br>||Men<br>||Wom<br>|en<br>|\n"
        "|---|---|---|---|---|---|---|\n"
        "|Employment status|Nov.<br>2025|Nov.<br>2026|Nov.<br>2025|Nov.<br>2026|"
        "Nov.<br>2025|Nov.<br>2026|\n"
        "|**VETERANS, 18 years and over**|||||||\n"
        "|Civilian labor force|<br>8,225|8,162|7,061|6,934|1,164|1,228|\n"
        "|Unemployed|.. <br>279|265|250|232|29|33|\n"
        "|Unemployment rate|3.4|3.2|3.5|3.3|2.5|2.7|\n"
    )
    compressed = compress_markdown_tables(doc)
    assert len(compressed.table_segments) == 1
    seg = compressed.table_segments[0]
    assert seg.caption.startswith("Table A-5. Employment status")
    joined = seg.header_line + "\n" + "\n".join(seg.row_lines)
    assert "<br>" not in joined
    assert "<mark>" not in joined
    assert "Col3" not in joined
    assert "Col5" not in joined
    assert seg.row_lines[0] == "Sub-section: VETERANS, 18 years and over"
    expected_row0 = (
        "- Employment status: Civilian labor force | Total (Nov. 2025): 8,225 | "
        "Total (Nov. 2026): 8,162 | Men (Nov. 2025): 7,061 | Men (Nov. 2026): 6,934 | "
        "Women (Nov. 2025): 1,164 | Women (Nov. 2026): 1,228"
    )
    assert seg.row_lines[1] == expected_row0
    assert seg.row_lines[2].startswith("- Employment status: Unemployed | Total (Nov. 2025): 279 |")


def test_compress_markdown_tables_flattens_shifted_headers_and_ignores_wrapped_row_labels() -> None:
    """Shifted two-row headers flatten cleanly and wrapped labels are not sub-sections."""
    doc = (
        "#### **ESTABLISHMENT DATA**\n\n"
        "#### **Table B-1. Employees on nonfarm payrolls by industry sector**\n\n"
        "|||Not season|ally adjusted|||Se|asonally adju|sted|Change|\n"
        "|---|---|---|---|---|---|---|---|---|---|\n"
        "|Industry|Nov.<br>2025|Sept.<br>2026|Oct.<br>2026<sup>p</sup>|"
        "Nov.<br>2026<sup>p</sup>|Nov.<br>2025|Sept.<br>2026|"
        "Oct.<br>2026<sup>p</sup>|Nov.<br>2026<sup>p</sup>|"
        "from:<br>Oct.2026 -<br>Nov.2026<sup>p</sup>|\n"
        "|Credit intermediation and related -<br>Continued||||||||||\n"
        "|Commercial banking|1,367.3|1,344.6|1,342.2|1,342.9|"
        "1,369.9|1,347.3|1,345.9|1,344.7|-1.2|\n"
        "|Securities, commodity contracts, funds,<br>trustsandotherfinancialvehicles||||||||||\n"
        "|,   i ,<br>investments, and related activities|1,158.8|1,172.0|1,185.0|1,184.7|"
        "1,154.1|1,174.3|1,178.8|1,180.6|1.8|\n"
    )
    compressed = compress_markdown_tables(doc)
    assert len(compressed.table_segments) == 1
    seg = compressed.table_segments[0]
    assert seg.caption == "Table B-1. Employees on nonfarm payrolls by industry sector"
    assert seg.row_lines[0] == "Sub-section: Credit intermediation and related - Continued"
    assert "<sup>" not in seg.row_lines[1]
    assert "Not seasonally adjusted (Nov. 2025): 1,367.3" in seg.row_lines[1]
    assert "Seasonally adjusted (Nov. 2026): 1,344.7" in seg.row_lines[1]
    assert "Change from: Oct.2026 - Nov.2026: -1.2" in seg.row_lines[1]
    assert not any(line.startswith("Sub-section: Securities") for line in seg.row_lines)


async def test_split_kv_table_rows_avoids_orphan_subsection_and_propagates_active_header() -> None:
    """KV chunking avoids orphaned sub-section headers and repeats active Sub-section: on splits."""
    doc = (
        "**Table A-5. Employment status by veteran status**\n\n"
        "|Employment status|Total (Nov. 2025)|Total (Nov. 2026)|\n"
        "|---|---|---|\n"
        "|**Other service-period veterans**|||\n"
        "|Civilian labor force|1,196|1,011|\n"
        "|Employed|1,158|974|\n"
        "|Unemployed|38|37|\n"
        "|Unemployment rate|3.2|3.6|\n"
        "|**NONVETERANS, 18 years and over**|||\n"
        "|Civilian noninstitutional population|248,161|249,691|\n"
        "|Civilian labor force|161,013|160,127|\n"
        "|Participation rate|64.9|64.1|\n"
        "|Employed|154,262|154,263|\n"
        "|Unemployed|6,751|5,864|\n"
        "|Unemployment rate|4.2|3.7|\n"
    )
    compressed = compress_markdown_tables(doc)

    # 1. Recursive small window splitting inside NONVETERANS
    rec_cfg = RecursiveConfig(chunk_size=120, chunk_overlap=16, table_format="key_value")
    rec_drafts = await chunk_with_kv_tables(
        compressed, config=rec_cfg, chunker=create_chunker(rec_cfg)
    )
    assert len(rec_drafts) >= 2
    for draft in rec_drafts:
        lines = draft.content.splitlines()
        assert not lines[-1].startswith("Sub-section:")
    target_chunks = [d for d in rec_drafts if "5,864" in d.content]
    assert len(target_chunks) == 1
    assert "Sub-section: NONVETERANS, 18 years and over" in target_chunks[0].content
    assert "3.7" in target_chunks[0].content

    # 2. Parent-Child propagation onto child continuation chunks
    pc_cfg = ParentChildConfig(
        parent_chunk_size=300,
        child_chunk_size=110,
        child_overlap=16,
        table_format="key_value",
    )
    pc_drafts = await chunk_with_kv_tables(
        compressed, config=pc_cfg, chunker=create_chunker(pc_cfg)
    )
    pc_children = [d for d in pc_drafts if d.chunk_level == "child"]
    target_children = [d for d in pc_children if "5,864" in d.content]
    assert len(target_children) == 1
    assert "Sub-section: NONVETERANS, 18 years and over" in target_children[0].content


def test_compress_tables_flattens_bare_year_two_row_headers() -> None:
    """Two-row headers with bare 4-digit years flatten into semantic period keys."""
    single_group_doc = (
        "**Table 1. Annual Revenue**\n\n"
        "||Revenue||\n"
        "|---|---|---|\n"
        "|Segment|2024|2025|\n"
        "|Cloud|120.5|148.2|\n"
        "|Services|40.0|42.5|\n"
    )
    compressed_single = compress_markdown_tables(single_group_doc)
    assert compressed_single.rejected_tables == []
    assert len(compressed_single.table_segments) == 1
    assert compressed_single.table_segments[0].row_lines == [
        "- Segment: Cloud | Revenue (2024): 120.5 | Revenue (2025): 148.2",
        "- Segment: Services | Revenue (2024): 40.0 | Revenue (2025): 42.5",
    ]

    repeating_group_doc = (
        "**Table 2. Workforce Totals**\n\n"
        "||Total||Men||\n"
        "|---|---|---|---|---|\n"
        "|Status|2024|2025|2024|2025|\n"
        "|Employed|100|105|60|62|\n"
    )
    compressed_repeating = compress_markdown_tables(repeating_group_doc)
    assert compressed_repeating.rejected_tables == []
    assert len(compressed_repeating.table_segments) == 1
    assert compressed_repeating.table_segments[0].row_lines == [
        "- Status: Employed | Total (2024): 100 | Total (2025): 105 | "
        "Men (2024): 60 | Men (2025): 62",
    ]


def test_compress_tables_keeps_valid_non_temporal_and_row_indexed_year_tables() -> None:
    """Non-temporal numeric tables, caption-only dates, and row-indexed years stay in KV."""
    blank_corner_doc = (
        "**Table 3. Hardware Catalog**\n\n"
        "||Units|Price|\n"
        "|---|---|---|\n"
        "|Widget A|1950|2010|\n"
        "|Widget B|300|45|\n"
    )
    compressed_blank = compress_markdown_tables(blank_corner_doc)
    assert compressed_blank.rejected_tables == []
    assert len(compressed_blank.table_segments) == 1
    assert compressed_blank.table_segments[0].row_lines == [
        "- Col1: Widget A | Units: 1950 | Price: 2010",
        "- Col1: Widget B | Units: 300 | Price: 45",
    ]

    caption_only_doc = (
        "**Balance Sheet as of Dec 31, 2025**\n\n"
        "|Asset|Amount ($M)|\n"
        "|---|---|\n"
        "|Cash|420.5|\n"
        "|Receivables|115.0|\n"
    )
    compressed_caption = compress_markdown_tables(caption_only_doc)
    assert compressed_caption.rejected_tables == []
    assert len(compressed_caption.table_segments) == 1

    row_indexed_doc = (
        "**Table 4. Multi-Year Summary**\n\n"
        "|Year|Revenue|Margin %|\n"
        "|---|---|---|\n"
        "|2023|100.0|18.2|\n"
        "|2024|120.0|19.5|\n"
        "|2025|145.0|21.0|\n"
    )
    compressed_rows = compress_markdown_tables(row_indexed_doc)
    assert compressed_rows.rejected_tables == []
    assert len(compressed_rows.table_segments) == 1


def test_compress_tables_rejects_synthetic_and_duplicate_numeric_headers() -> None:
    """Missing ColN or duplicate keys on numeric columns fall back to raw Markdown."""
    synthetic_doc = (
        "**Table 5. Broken Header**\n\n|Metric|Total||\n|---|---|---|\n|Revenue|100|120|\n"
    )
    compressed_syn = compress_markdown_tables(synthetic_doc)
    assert compressed_syn.table_segments == []
    assert len(compressed_syn.rejected_tables) == 1
    assert compressed_syn.rejected_tables[0].reason == "synthetic_column_header"
    assert "|Revenue|100|120|" in compressed_syn.text

    duplicate_doc = (
        "**Table 6. Duplicate Header**\n\n|Metric|Total|Total|\n|---|---|---|\n|Revenue|100|120|\n"
    )
    compressed_dup = compress_markdown_tables(duplicate_doc)
    assert compressed_dup.table_segments == []
    assert len(compressed_dup.rejected_tables) == 1
    assert compressed_dup.rejected_tables[0].reason == "duplicate_numeric_column_keys"
    assert "|Metric|Total|Total|" in compressed_dup.text


def test_compress_tables_rejects_unconsumed_three_row_period_headers() -> None:
    """Three-row headers leaving a period row in data_rows trigger raw Markdown fallback."""
    month_year_doc = (
        "**Table 7. Three-Row Month Header**\n\n"
        "||Seasonally adjusted||\n"
        "|---|---|---|\n"
        "|Series|Rate|Rate|\n"
        "|Category|Nov. 2025|Nov. 2026|\n"
        "|All workers|4.1|4.2|\n"
    )
    compressed_my = compress_markdown_tables(month_year_doc)
    assert compressed_my.table_segments == []
    assert len(compressed_my.rejected_tables) == 1
    assert compressed_my.rejected_tables[0].reason == "unconsumed_period_row"
    assert "|Category|Nov. 2025|Nov. 2026|" in compressed_my.text

    bare_year_doc = (
        "**Table 8. Three-Row Year Header**\n\n"
        "||Total||Men||\n"
        "|---|---|---|---|---|\n"
        "|Group|Level A|Level B|Level C|Level D|\n"
        "|Category|2024|2025|2024|2025|\n"
        "|Employed|100.5|105.2|60.1|62.4|\n"
    )
    compressed_yr = compress_markdown_tables(bare_year_doc)
    assert compressed_yr.table_segments == []
    assert len(compressed_yr.rejected_tables) == 1
    assert compressed_yr.rejected_tables[0].reason == "unconsumed_period_row"
    assert "|Category|2024|2025|2024|2025|" in compressed_yr.text


def test_validate_kv_table_enforces_conditional_period_preservation() -> None:
    """Raw period headers missing from final column keys fail; non-period columns pass."""
    table = _ParsedPipeTable(
        start_line=0,
        end_line=3,
        start_char=0,
        end_char=100,
        headers=["Metric", "Nov. 2025", "Nov. 2026", "Change"],
        rows=[["Rate", "4.1", "4.2", "0.1"]],
        raw_markdown="",
        section_path=None,
        nearest_heading=None,
        caption="Table 9. Rates",
    )
    assert (
        _validate_kv_table(
            table,
            ["Metric", "Prior Period", "Nov. 2026", "Change"],
            table.rows,
            used_subheader=False,
        )
        == "lost_period_in_column_key"
    )
    assert (
        _validate_kv_table(
            table,
            ["Metric", "Nov. 2025", "Nov. 2026", "Change"],
            table.rows,
            used_subheader=False,
        )
        is None
    )


async def test_mixed_valid_and_rejected_tables_preserve_page_spans_and_chunk() -> None:
    """A rejected table stays raw Markdown while sibling KV tables and PageSpans stay intact."""
    page1 = (
        "## Section One\n\n"
        "**Table 1. Valid Specs**\n"
        "|Pin|Voltage|\n"
        "|---|---|\n"
        "|GP0|3.3V|\n"
        "|GP1|1.8V|"
    )
    page2 = (
        "## Section Two\n\n"
        "**Table 2. Broken Numeric Header**\n"
        "|Metric|Total||\n"
        "|---|---|---|\n"
        "|Revenue|100|120|\n\n"
        "Closing summary paragraph."
    )
    raw = f"{page1}\n\n{page2}"
    spans = [
        PageSpan(page_number=1, start_char=0, end_char=len(page1)),
        PageSpan(page_number=2, start_char=len(page1) + 2, end_char=len(raw)),
    ]

    compressed = compress_markdown_tables(raw, spans)
    assert len(compressed.table_segments) == 1
    assert compressed.table_segments[0].caption == "Table 1. Valid Specs"
    assert len(compressed.rejected_tables) == 1
    assert compressed.rejected_tables[0].reason == "synthetic_column_header"
    assert "|Metric|Total||" in compressed.text
    assert compressed.page_map[1].end_char == len(compressed.text)
    page2_text = compressed.text[
        compressed.page_map[1].start_char : compressed.page_map[1].end_char
    ]
    assert page2_text.startswith("## Section Two")
    assert page2_text.endswith("Closing summary paragraph.")

    cfg = RecursiveConfig(chunk_size=128, chunk_overlap=16, table_format="key_value")
    drafts = await chunk_with_kv_tables(compressed, config=cfg, chunker=create_chunker(cfg))
    assert any("Table: Table 1. Valid Specs" in d.content for d in drafts)
    assert any("|Revenue|100|120|" in d.content for d in drafts)
    assert any("Closing summary paragraph." in d.content for d in drafts)
