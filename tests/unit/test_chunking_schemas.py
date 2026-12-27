"""Unit tests for ChunkingConfig discriminated union and canonical hashing."""

from typing import Any

import pytest
from pydantic import ValidationError

from chunk_me.schemas.chunking import (
    ChunkingConfig,
    ChunkingConfigAdapter,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
    compute_config_hash,
)


@pytest.mark.parametrize(
    "payload",
    [
        {"strategy": "recursive", "chunk_size": 128, "chunk_overlap": 128},
        {"strategy": "recursive", "chunk_size": 128, "chunk_overlap": 200},
        {"strategy": "recursive", "separators": []},
        {"strategy": "recursive", "unknown_field": 1},
        {"strategy": "recursive", "embedding_provider": "cohere"},
        {"strategy": "parent_child", "parent_chunk_size": 512, "child_chunk_size": 512},
        {
            "strategy": "parent_child",
            "parent_chunk_size": 512,
            "child_chunk_size": 128,
            "child_overlap": 128,
        },
        {
            "strategy": "parent_child",
            "parent_chunk_size": 512,
            "parent_overlap": 512,
            "child_chunk_size": 128,
        },
        {"strategy": "semantic", "breakpoint_threshold": 0.05},
        {"strategy": "semantic", "breakpoint_threshold": 1.0},
        {"strategy": "semantic", "min_chunk_size": 300, "max_chunk_size": 256},
        {"strategy": "semantic", "max_chunk_size": 128, "chunk_overlap": 128},
        {"strategy": "markdown", "headers_to_split_on": []},
        {"strategy": "markdown", "headers_to_split_on": ["H1"]},
        {"strategy": "markdown", "max_chunk_size": 128, "chunk_overlap": 128},
    ],
)
def test_chunking_config_rejects_invalid_payloads(payload: dict[str, Any]) -> None:
    """All strategy variants enforce bounds, ordering, header syntax, and extra='forbid'."""
    with pytest.raises(ValidationError):
        ChunkingConfigAdapter.validate_python(payload)


def test_markdown_normalization_and_header_deduplication() -> None:
    """ATX headers deduplicate and strip_headers=True forces repeat_section_header=False."""
    md = MarkdownConfig(headers_to_split_on=["#", "##", "#"])
    assert md.headers_to_split_on == ["#", "##"]

    md_stripped_repeat = MarkdownConfig(strip_headers=True, repeat_section_header=True)
    md_stripped_plain = MarkdownConfig(strip_headers=True, repeat_section_header=False)
    assert md_stripped_repeat.repeat_section_header is False
    assert compute_config_hash(md_stripped_repeat) == compute_config_hash(md_stripped_plain)


@pytest.mark.parametrize(
    ("config", "expected_sha256"),
    [
        # Pre-M14 canonical fields: strategy, chunk_size, chunk_overlap, separators,
        # contextual_prefix=False.
        (
            RecursiveConfig(chunk_size=512, chunk_overlap=64),
            "0faae49a9f9fa84fbce6745fa7182ec6b26d705269fc3bb5c455f133cb9eabe5",
        ),
        # Pre-M14 canonical fields: strategy, parent_chunk_size, parent_overlap,
        # child_chunk_size, child_overlap, contextual_prefix=False.
        (
            ParentChildConfig(),
            "65b77ba5d5e349dfc1dd71849e21553333c0fa74880bc211c32f153346e2cdd1",
        ),
        # Pre-M14 canonical fields: strategy, headers_to_split_on, max_chunk_size,
        # strip_headers, contextual_prefix=False.
        (
            MarkdownConfig(),
            "32702510d0b20d6a8a30b3a4d9cf2d8266fd9490181d13fa4b366790907b0a07",
        ),
        # Pre-M14 canonical fields: strategy, breakpoint_threshold, min_chunk_size,
        # max_chunk_size=None, contextual_prefix=False.
        (
            SemanticConfig(),
            "1a1e98f4d4b2b68062cd0e3b4087c0d0402a5d278240d11edbccde13c0194be8",
        ),
    ],
)
def test_default_configs_match_legacy_canonical_sha256_digests(
    config: ChunkingConfig,
    expected_sha256: str,
) -> None:
    """Default opt-in M14/M15/provider fields must preserve exact pre-M14 canonical hashes."""
    digest = compute_config_hash(config)
    assert len(digest) == 64
    assert digest == expected_sha256


def test_compute_config_hash_is_order_independent() -> None:
    """Key ordering in input dict does not affect canonical config hash."""
    c1 = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    c2 = ChunkingConfigAdapter.validate_python(
        {"chunk_overlap": 64, "strategy": "recursive", "chunk_size": 512}
    )
    assert compute_config_hash(c1) == compute_config_hash(c2)


@pytest.mark.parametrize(
    ("base", "variant"),
    [
        (RecursiveConfig(), RecursiveConfig(chunk_overlap=32)),
        (RecursiveConfig(), RecursiveConfig(contextual_prefix=True)),
        (RecursiveConfig(), RecursiveConfig(embedding_provider="openrouter")),
        (RecursiveConfig(), RecursiveConfig(strip_headers_footers=True)),
        (RecursiveConfig(), RecursiveConfig(normalize_dot_leaders=True)),
        (RecursiveConfig(), RecursiveConfig(table_format="key_value")),
        (RecursiveConfig(), RecursiveConfig(include_figures=True)),
        (ParentChildConfig(), ParentChildConfig(parent_overlap=64)),
        (ParentChildConfig(), ParentChildConfig(contextual_prefix=True)),
        (MarkdownConfig(), MarkdownConfig(repeat_section_header=True)),
        (MarkdownConfig(), MarkdownConfig(chunk_overlap=0)),
        (SemanticConfig(), SemanticConfig(min_chunk_size=64, max_chunk_size=256)),
        (SemanticConfig(), SemanticConfig(probe_window_threshold=0)),
        (SemanticConfig(), SemanticConfig(probe_window_tokens=64)),
        (SemanticConfig(), SemanticConfig(max_chunk_size=256, chunk_overlap=0)),
    ],
)
def test_opt_in_flags_diverge_config_hash(base: ChunkingConfig, variant: ChunkingConfig) -> None:
    """Enabling any opt-in chunking, preprocessing, or provider flag changes config_hash."""
    assert compute_config_hash(base) != compute_config_hash(variant)
