"""Unit tests for ChunkingConfig discriminated union and canonical hashing."""

import hashlib
import json

import pytest
from pydantic import ValidationError

from chunk_me.schemas.chunking import (
    ChunkingConfigAdapter,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
    compute_config_hash,
)


def test_discriminated_union_parses_all_variants() -> None:
    """ChunkingConfigAdapter resolves all four strategy variants from raw dicts."""
    rec = ChunkingConfigAdapter.validate_python(
        {"strategy": "recursive", "chunk_size": 256, "chunk_overlap": 32}
    )
    pc = ChunkingConfigAdapter.validate_python(
        {
            "strategy": "parent_child",
            "parent_chunk_size": 1000,
            "child_chunk_size": 200,
            "child_overlap": 20,
        }
    )
    sem = ChunkingConfigAdapter.validate_python(
        {"strategy": "semantic", "breakpoint_threshold": 0.8, "min_chunk_size": 64}
    )
    md = ChunkingConfigAdapter.validate_python(
        {"strategy": "markdown", "headers_to_split_on": ["#", "##"], "strip_headers": True}
    )

    assert isinstance(rec, RecursiveConfig)
    assert isinstance(pc, ParentChildConfig)
    assert isinstance(sem, SemanticConfig)
    assert isinstance(md, MarkdownConfig)


def test_recursive_config_validation() -> None:
    """RecursiveConfig rejects overlap >= size, empty separators, and extra fields."""
    with pytest.raises(ValidationError):
        RecursiveConfig(chunk_size=128, chunk_overlap=128)
    with pytest.raises(ValidationError):
        RecursiveConfig(chunk_size=128, chunk_overlap=200)
    with pytest.raises(ValidationError):
        RecursiveConfig(separators=[])
    with pytest.raises(ValidationError):
        ChunkingConfigAdapter.validate_python({"strategy": "recursive", "unknown_field": 1})


def test_parent_child_config_validation() -> None:
    """ParentChildConfig enforces child_overlap < child_chunk_size < parent_chunk_size."""
    with pytest.raises(ValidationError):
        ParentChildConfig(parent_chunk_size=512, child_chunk_size=512, child_overlap=16)
    with pytest.raises(ValidationError):
        ParentChildConfig(parent_chunk_size=512, child_chunk_size=128, child_overlap=128)


def test_semantic_and_markdown_config_validation() -> None:
    """SemanticConfig and MarkdownConfig enforce bounds and deduplicate ATX headers."""
    with pytest.raises(ValidationError):
        SemanticConfig(breakpoint_threshold=0.05)
    with pytest.raises(ValidationError):
        SemanticConfig(breakpoint_threshold=1.0)
    with pytest.raises(ValidationError):
        MarkdownConfig(headers_to_split_on=[])
    with pytest.raises(ValidationError):
        MarkdownConfig(headers_to_split_on=["H1"])

    md = MarkdownConfig(headers_to_split_on=["#", "##", "#"])
    assert md.headers_to_split_on == ["#", "##"]


def test_compute_config_hash_is_deterministic_and_sensitive() -> None:
    """Identical configs hash identically; any parameter change produces a distinct digest."""
    c1 = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    c2 = ChunkingConfigAdapter.validate_python(
        {"chunk_overlap": 64, "strategy": "recursive", "chunk_size": 512}
    )
    c3 = RecursiveConfig(chunk_size=512, chunk_overlap=32)

    h1 = compute_config_hash(c1)
    h2 = compute_config_hash(c2)
    h3 = compute_config_hash(c3)

    assert len(h1) == 64
    assert h1 == h2
    assert h1 != h3


def test_ablation_chunking_fields_and_backwards_compatible_defaults() -> None:
    """New index-time fields validate bounds, affect hashes, and keep legacy defaults."""
    pc_default = ParentChildConfig()
    assert pc_default.parent_overlap == 0
    assert pc_default.contextual_prefix is False
    pc_overlap = ParentChildConfig(parent_overlap=64, contextual_prefix=True)
    assert compute_config_hash(pc_default) != compute_config_hash(pc_overlap)

    with pytest.raises(ValidationError):
        ParentChildConfig(parent_chunk_size=512, parent_overlap=512, child_chunk_size=128)

    sem_default = SemanticConfig()
    assert sem_default.max_chunk_size is None
    assert sem_default.contextual_prefix is False
    sem_capped = SemanticConfig(min_chunk_size=64, max_chunk_size=256)
    assert compute_config_hash(sem_default) != compute_config_hash(sem_capped)

    with pytest.raises(ValidationError):
        SemanticConfig(min_chunk_size=300, max_chunk_size=256)

    rec = RecursiveConfig(contextual_prefix=True)
    md = MarkdownConfig(contextual_prefix=True)
    assert rec.contextual_prefix is True
    assert md.contextual_prefix is True


def test_embedding_provider_config_defaults_hashing_and_validation() -> None:
    """Default gemini keeps legacy hash; openrouter produces a distinct hash; invalid rejected."""
    gem = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    assert gem.embedding_provider == "gemini"
    assert compute_config_hash(gem) == compute_config_hash(
        RecursiveConfig(chunk_size=512, chunk_overlap=64, embedding_provider="gemini")
    )

    or_cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64, embedding_provider="openrouter")
    assert compute_config_hash(or_cfg) != compute_config_hash(gem)

    for variant in (
        ParentChildConfig(embedding_provider="openrouter"),
        SemanticConfig(embedding_provider="openrouter"),
        MarkdownConfig(embedding_provider="openrouter"),
    ):
        assert variant.embedding_provider == "openrouter"

    with pytest.raises(ValidationError):
        ChunkingConfigAdapter.validate_python(
            {"strategy": "recursive", "embedding_provider": "cohere"}
        )


def test_markdown_and_semantic_advanced_options_validation_and_backward_compatible_hash() -> None:
    """New optional Markdown/Semantic fields preserve legacy hashes at defaults and validate."""
    md_default = MarkdownConfig()
    legacy_md_payload = {
        "strategy": "markdown",
        "headers_to_split_on": ["#", "##", "###"],
        "max_chunk_size": 800,
        "strip_headers": False,
        "contextual_prefix": False,
    }
    expected_md_hash = hashlib.sha256(
        json.dumps(legacy_md_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert compute_config_hash(md_default) == expected_md_hash

    md_repeat = MarkdownConfig(repeat_section_header=True)
    md_zero_overlap = MarkdownConfig(chunk_overlap=0)
    assert compute_config_hash(md_repeat) != expected_md_hash
    assert compute_config_hash(md_zero_overlap) != expected_md_hash

    with pytest.raises(ValidationError):
        MarkdownConfig(max_chunk_size=128, chunk_overlap=128)

    md_stripped_repeat = MarkdownConfig(strip_headers=True, repeat_section_header=True)
    md_stripped_plain = MarkdownConfig(strip_headers=True, repeat_section_header=False)
    assert md_stripped_repeat.repeat_section_header is False
    assert compute_config_hash(md_stripped_repeat) == compute_config_hash(md_stripped_plain)

    sem_default = SemanticConfig()
    legacy_sem_payload = {
        "strategy": "semantic",
        "breakpoint_threshold": 0.75,
        "min_chunk_size": 128,
        "max_chunk_size": None,
        "contextual_prefix": False,
    }
    expected_sem_hash = hashlib.sha256(
        json.dumps(legacy_sem_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert compute_config_hash(sem_default) == expected_sem_hash

    sem_no_probe = SemanticConfig(probe_window_threshold=0)
    sem_custom_probe = SemanticConfig(probe_window_tokens=64)
    sem_zero_overlap = SemanticConfig(max_chunk_size=256, chunk_overlap=0)
    assert compute_config_hash(sem_no_probe) != expected_sem_hash
    assert compute_config_hash(sem_custom_probe) != expected_sem_hash
    assert compute_config_hash(sem_zero_overlap) != expected_sem_hash

    with pytest.raises(ValidationError):
        SemanticConfig(max_chunk_size=128, chunk_overlap=128)


def test_m14_preprocessing_options_preserve_default_hash_and_diverge_when_enabled() -> None:
    """Default M14 flags match pre-M14 canonical hashes; enabling any flag produces a new hash."""
    base = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    explicit_defaults = RecursiveConfig(
        chunk_size=512,
        chunk_overlap=64,
        strip_headers_footers=False,
        normalize_dot_leaders=False,
        table_format="markdown",
    )
    assert compute_config_hash(base) == compute_config_hash(explicit_defaults)

    h_base = compute_config_hash(base)
    h_clean = compute_config_hash(
        RecursiveConfig(chunk_size=512, chunk_overlap=64, strip_headers_footers=True)
    )
    h_dot = compute_config_hash(
        RecursiveConfig(chunk_size=512, chunk_overlap=64, normalize_dot_leaders=True)
    )
    h_kv = compute_config_hash(
        RecursiveConfig(chunk_size=512, chunk_overlap=64, table_format="key_value")
    )
    assert len({h_base, h_clean, h_dot, h_kv}) == 4


def test_m15_include_figures_preserves_default_hash_and_diverges_when_enabled() -> None:
    """include_figures=False matches pre-M15 hashes; True produces a distinct hash."""
    base = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    explicit_false = RecursiveConfig(chunk_size=512, chunk_overlap=64, include_figures=False)
    enabled = RecursiveConfig(chunk_size=512, chunk_overlap=64, include_figures=True)

    assert compute_config_hash(base) == compute_config_hash(explicit_false)
    assert compute_config_hash(base) != compute_config_hash(enabled)
