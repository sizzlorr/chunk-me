"""Unit tests for DocumentStructureAnalyzer feature extraction and heuristic fallback."""

from chunk_me.schemas.chunking import MarkdownConfig, ParentChildConfig, RecursiveConfig
from chunk_me.schemas.profiler import DocumentFeatures
from chunk_me.services.analyzer import DocumentStructureAnalyzer


def test_analyzer_extracts_headers_ignores_fenced_comments_and_counts_tables() -> None:
    """Analyzer counts true ATX headers, ignores code-fence comments, and extracts excerpts."""
    md = (
        "# Architecture\n"
        "Introductory paragraph explaining the system.\n\n"
        "## Retrieval\n"
        "- Dense vector lookup\n"
        "- Sparse BM25 FTS\n\n"
        "| Mode | Speed |\n"
        "| :--- | :--- |\n"
        "| Fast | 12ms |\n\n"
        "### Implementation\n"
        "```python\n"
        "# This Python comment must NOT count as a Markdown header\n"
        "def run() -> None:\n"
        "    pass\n"
        "```\n"
    )
    analyzer = DocumentStructureAnalyzer()
    features = analyzer.analyze(
        raw_text=md,
        filename="arch.md",
        content_type="text/markdown",
        page_count=1,
    )

    assert features.detected_format == "markdown"
    assert features.header_count == 3
    assert features.max_header_depth == 3
    assert features.code_block_count == 1
    assert features.code_ratio > 0.0
    assert features.table_line_count == 3
    assert features.list_item_count == 2
    assert features.token_count > 0
    assert len(features.sample_excerpts) >= 1
    assert all(len(ex) <= 300 for ex in features.sample_excerpts)


def test_analyzer_heuristic_selects_strategy_by_structure() -> None:
    """Heuristic fallback picks markdown for header-rich, parent_child for long, else recursive."""
    analyzer = DocumentStructureAnalyzer()

    md_features = DocumentFeatures(
        char_count=3000,
        word_count=500,
        token_count=700,
        page_count=1,
        paragraph_count=10,
        avg_paragraph_tokens=60.0,
        header_count=6,
        header_density_per_1k_tokens=8.5,
        max_header_depth=3,
        code_block_count=1,
        code_ratio=0.1,
        table_line_count=0,
        table_ratio=0.0,
        list_item_count=4,
        detected_format="markdown",
        sample_excerpts=["# Architecture"],
    )
    md_rec = analyzer.recommend_heuristic(md_features)
    assert isinstance(md_rec.recommended_config, MarkdownConfig)
    assert md_rec.used_fallback is True

    long_pdf = md_features.model_copy(
        update={
            "token_count": 4000,
            "page_count": 8,
            "header_count": 0,
            "header_density_per_1k_tokens": 0.0,
            "detected_format": "pdf",
        }
    )
    pc_rec = analyzer.recommend_heuristic(long_pdf)
    assert isinstance(pc_rec.recommended_config, ParentChildConfig)
    assert pc_rec.used_fallback is True

    short_txt = md_features.model_copy(
        update={
            "token_count": 350,
            "page_count": 1,
            "header_count": 0,
            "header_density_per_1k_tokens": 0.0,
            "detected_format": "text",
        }
    )
    rec_rec = analyzer.recommend_heuristic(short_txt)
    assert isinstance(rec_rec.recommended_config, RecursiveConfig)
    assert rec_rec.used_fallback is True
