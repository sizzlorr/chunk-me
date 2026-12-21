"""Risk-aware recommendation calibration, M14 PDF guardrails, and confidence ceilings."""

from chunk_me.schemas.chunking import (
    ChunkingConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
    TableFormat,
)
from chunk_me.schemas.profiler import ConfidenceTier, DocumentFeatures, ProfilerRecommendation

_DOT_LEADER_CHAR_RATIO_THRESHOLD = 0.05
_DOT_LEADER_LINE_COUNT_THRESHOLD = 15
_KV_TABLE_LINE_COUNT_THRESHOLD = 25
_KV_TABLE_RATIO_THRESHOLD = 0.05


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        clean = item.strip()
        if clean and clean not in seen:
            seen.add(clean)
            result.append(clean)
    return result


def _apply_m14_calibration(
    config: ChunkingConfig,
    alternative_config: ChunkingConfig | None,
    features: DocumentFeatures,
    reasoning: str,
    factors: list[str],
) -> tuple[ChunkingConfig, ChunkingConfig | None, str]:
    """Apply deterministic M14 flags, clamp unsupported header stripping, and update notes."""
    m14_updates: dict[str, object] = {}
    notes: list[str] = []
    existing_lower = reasoning.lower()

    if features.header_footer_blocks_stripped > 0:
        m14_updates["strip_headers_footers"] = True
        factors.append(
            f"Repeating headers/footers ({features.header_footer_blocks_stripped} blocks)"
        )
        if "strip_headers_footers" not in existing_lower and "running header" not in existing_lower:
            notes.append(
                f"Enabled strip_headers_footers ({features.header_footer_blocks_stripped} "
                "repeating margin blocks removed)."
            )
    elif config.strip_headers_footers or (
        alternative_config is not None and alternative_config.strip_headers_footers
    ):
        m14_updates["strip_headers_footers"] = False

    if (
        features.dot_leader_char_ratio >= _DOT_LEADER_CHAR_RATIO_THRESHOLD
        or features.dot_leader_line_count >= _DOT_LEADER_LINE_COUNT_THRESHOLD
    ):
        m14_updates["normalize_dot_leaders"] = True
        factors.append(f"Dot-leader table bloat ({features.dot_leader_line_count} lines)")
        if "dot" not in existing_lower:
            notes.append(
                f"Enabled normalize_dot_leaders ({features.dot_leader_line_count} "
                "dot-leader lines)."
            )

    if (
        features.table_line_count >= _KV_TABLE_LINE_COUNT_THRESHOLD
        or features.table_ratio >= _KV_TABLE_RATIO_THRESHOLD
    ):
        kv_format: TableFormat = "key_value"
        m14_updates["table_format"] = kv_format
        factors.append("Key-value table compression enabled")
        if "key-value" not in existing_lower and "table_format" not in existing_lower:
            notes.append("Enabled Key-Value table compression for dense Markdown/pipe tables.")

    has_captioned_figure = bool(features.figure_samples)
    if features.figure_count > 0 and (has_captioned_figure or features.figure_count >= 2):
        m14_updates["include_figures"] = True
        factors.append(f"Extracted PDF diagrams ({features.figure_count} figures)")
        if "include_figures" not in existing_lower and "figure" not in existing_lower:
            notes.append(
                f"Enabled include_figures ({features.figure_count} detected diagrams for Vision "
                "captioning)."
            )
    elif features.figure_count == 0 and (
        config.include_figures
        or (alternative_config is not None and alternative_config.include_figures)
    ):
        m14_updates["include_figures"] = False

    if m14_updates:
        config = config.model_copy(update=m14_updates)
        if alternative_config is not None:
            alternative_config = alternative_config.model_copy(update=m14_updates)

    if notes:
        reasoning = f"{reasoning.rstrip()} {' '.join(notes)}"

    return config, alternative_config, reasoning


def calibrate_recommendation(
    recommendation: ProfilerRecommendation,
    features: DocumentFeatures,
) -> ProfilerRecommendation:
    """Apply size bounds, alternative config, risk warnings, and confidence ceilings."""
    config = recommendation.recommended_config
    warnings = list(recommendation.risk_warnings)
    factors = list(recommendation.calibration_factors)
    alternative_config: ChunkingConfig | None = recommendation.alternative_config

    has_code_or_tables = (
        features.code_block_count > 0 or features.code_ratio >= 0.08 or features.table_ratio >= 0.05
    )
    is_long_for_semantic = features.token_count >= 3000

    # 1. Parameter guardrail: keep LLM/heuristic strategy transparent, but cap uncapped Semantic.
    if isinstance(config, SemanticConfig) and (has_code_or_tables or is_long_for_semantic):
        desired_cap = (
            1024 if (features.max_code_block_tokens >= 300 or features.code_ratio >= 0.15) else 800
        )
        safe_cap = max(config.min_chunk_size, desired_cap)
        if config.max_chunk_size is None or config.max_chunk_size > 1024:
            was_uncapped = config.max_chunk_size is None
            config = config.model_copy(update={"max_chunk_size": safe_cap})
            if was_uncapped:
                warnings.append(
                    f"Capped Semantic max_chunk_size to {safe_cap} tokens to prevent oversized "
                    "multi-page code or table chunks from diluting embeddings."
                )
            else:
                warnings.append(
                    f"Tightened Semantic max_chunk_size to {safe_cap} tokens to bound chunk "
                    "variance across technical sections."
                )

    use_prefix = features.page_count >= 4 or features.header_count >= 3
    heavy_technical_doc = (
        features.has_mixed_code_and_prose
        or features.max_code_block_tokens >= 200
        or features.page_count >= 8
        or features.token_count >= 6000
    )

    if isinstance(config, SemanticConfig) and heavy_technical_doc:
        warnings.append(
            "Semantic Breakpoints runs a 2-pass sentence embedding pipeline; on large technical "
            "documents this increases indexing latency and free-tier Gemini quota usage "
            "(consider switching embedding provider to OpenRouter if HTTP 429 occurs)."
        )
        if alternative_config is None:
            alternative_config = ParentChildConfig(
                parent_chunk_size=1200,
                parent_overlap=120,
                child_chunk_size=256,
                child_overlap=32,
                contextual_prefix=use_prefix,
                embedding_provider=config.embedding_provider,
            )
    elif features.token_count >= 12000:
        warnings.append(
            f"Large document (~{features.token_count:,} tokens): consider OpenRouter embeddings "
            "if Gemini free-tier per-minute quota limits (HTTP 429) occur."
        )

    if (
        features.has_mixed_code_and_prose
        and isinstance(config, ParentChildConfig)
        and alternative_config is None
    ):
        alternative_config = RecursiveConfig(
            chunk_size=768,
            chunk_overlap=96,
            contextual_prefix=use_prefix,
            embedding_provider=config.embedding_provider,
        )

    if (
        features.late_code_ratio >= 0.15
        and features.code_ratio > 0.0
        and features.late_code_ratio > features.code_ratio * 1.4
    ):
        warnings.append(
            "Detected higher code listing density in later chapters/appendices; verify chunk "
            "size caps keep full listings retrievable."
        )

    # 2. Deterministic confidence calibration & factor attribution.
    calibrated_conf = min(0.88, max(0.45, float(recommendation.confidence)))
    complexity_hits = 0

    if recommendation.used_fallback:
        factors.append("Heuristic fallback (no LLM review)")
        calibrated_conf = min(calibrated_conf, 0.78)

    if features.has_mixed_code_and_prose:
        factors.append("Mixed code and prose layout")
        calibrated_conf = min(calibrated_conf, 0.78)
        complexity_hits += 1

    if features.page_count >= 8:
        factors.append(f"Multi-page document ({features.page_count} pages)")
        calibrated_conf = min(calibrated_conf, 0.78)
        complexity_hits += 1

    high_p95_variance = features.paragraph_token_p95 >= 250.0 or (
        features.avg_paragraph_tokens > 0.0
        and features.paragraph_token_p95 >= features.avg_paragraph_tokens * 3.0
        and features.paragraph_token_p95 >= 120.0
    )
    if high_p95_variance:
        factors.append(
            f"High paragraph size variance (p95={round(features.paragraph_token_p95)} tok)"
        )
        calibrated_conf = min(calibrated_conf, 0.76)
        complexity_hits += 1

    if (
        features.late_code_ratio >= 0.15
        and features.code_ratio > 0.0
        and features.late_code_ratio > features.code_ratio * 1.4
    ):
        factors.append("Late-section code concentration")
        calibrated_conf = min(calibrated_conf, 0.74)
        complexity_hits += 1

    if features.table_ratio >= 0.10:
        factors.append("Dense tabular content")
        calibrated_conf = min(calibrated_conf, 0.76)
        complexity_hits += 1

    if recommendation.used_fallback and complexity_hits >= 3:
        calibrated_conf = min(calibrated_conf, 0.62)

    if not factors:
        factors.append("Uniform low-variance document structure")

    # 3. Deterministic M14/M15 PDF preprocessing & figure opt-in recommendations.
    config, alternative_config, reasoning = _apply_m14_calibration(
        config,
        alternative_config,
        features,
        recommendation.reasoning,
        factors,
    )
    if features.figure_count > 0 and config.include_figures:
        warnings.append(
            f"Detected {features.figure_count} PDF figure(s): indexing with Vision AI uses "
            "multimodal API quota and daily budget (captions are cached by SHA-256 across "
            "re-indexes; click Clean Baseline to skip figures)."
        )

    calibrated_conf = round(max(0.45, min(0.88, calibrated_conf)), 2)
    confidence_tier: ConfidenceTier = (
        "high" if calibrated_conf >= 0.80 else ("medium" if calibrated_conf >= 0.65 else "low")
    )

    return recommendation.model_copy(
        update={
            "recommended_config": config,
            "reasoning": reasoning,
            "confidence": calibrated_conf,
            "confidence_tier": confidence_tier,
            "calibration_factors": _dedupe_preserve_order(factors),
            "risk_warnings": _dedupe_preserve_order(warnings),
            "alternative_config": alternative_config,
        }
    )
