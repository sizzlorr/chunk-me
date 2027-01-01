import {
  RERANKER_MODELS,
  type ArenaMode,
  type ChunkingConfig,
  type ContextOrder,
  type FtsMode,
  type ParentScoreAggregation,
  type RerankerModel,
  type RetrievalMode,
  type RetrievalSnapshot,
  type SidePipelineConfig,
} from "../api/types";
import { formatDurationMs } from "./format";

const DEFAULT_RECURSIVE_SEPARATORS_JSON = JSON.stringify(["\n\n", "\n", ". ", " ", ""]);

export function formatChunkingAdvancedTags(config: ChunkingConfig): string[] {
  const tags: string[] = [];
  switch (config.strategy) {
    case "recursive":
      if (JSON.stringify(config.separators) !== DEFAULT_RECURSIVE_SEPARATORS_JSON) {
        tags.push("custom-seps");
      }
      break;
    case "parent_child":
      break;
    case "semantic":
      if (config.probe_window_threshold !== null && config.probe_window_threshold !== undefined) {
        tags.push(`probe=${config.probe_window_threshold}`);
      }
      if (config.probe_window_tokens !== null && config.probe_window_tokens !== undefined) {
        tags.push(`ptok=${config.probe_window_tokens}`);
      }
      if (config.chunk_overlap !== null && config.chunk_overlap !== undefined) {
        tags.push(`ovlp=${config.chunk_overlap}`);
      }
      break;
    case "markdown":
      if (config.strip_headers) {
        tags.push("strip-hdr");
      } else if (config.repeat_section_header) {
        tags.push("+repeat-hdr");
      }
      if (config.chunk_overlap !== null && config.chunk_overlap !== undefined) {
        tags.push(`ovlp=${config.chunk_overlap}`);
      }
      break;
  }
  if (config.strip_headers_footers) {
    tags.push("+clean");
  }
  if (config.normalize_dot_leaders) {
    tags.push("+dotclean");
  }
  if (config.table_format === "key_value") {
    tags.push("+KV tables");
  }
  if (config.include_figures) {
    tags.push("+figures");
  }
  return tags;
}

export const DEFAULT_RERANKER_MODEL: RerankerModel = "ms-marco-MiniLM-L-12-v2";
export const DEFAULT_LLM_RERANKER_MODEL = "gemini-3.5-flash-lite";

export const DEFAULT_SIDE_PIPELINE_CONFIG: SidePipelineConfig = {
  retrieval_mode: "hybrid_rrf",
  use_reranker: true,
  reranker_model: null,
  llm_reranker_model: null,
  top_k: 5,
  max_context_tokens: null,
  hydrate_parents: true,
  rerank_target: "child",
  parent_score_aggregation: "max",
  rrf_k: 60,
  dense_weight: 1,
  sparse_weight: 1,
  fts_mode: "strict_with_or_fallback",
  fts_length_norm: false,
  candidate_multiplier: null,
  min_candidates: null,
  rerank_pool_size: null,
  strict_citations: true,
  context_order: "relevance",
  include_metadata_headers: true,
  use_custom_instructions: true,
  custom_instructions: null,
  temperature: 0.2,
  max_tokens: 2048,
};

export function formatRetrievalTooltip(snapshot: RetrievalSnapshot): string {
  const { telemetry } = snapshot;
  const modeLabel = formatRetrievalModeShort(telemetry.retrieval_mode ?? "hybrid_rrf");
  const rerankCost =
    telemetry.rerank_cost_usd && telemetry.rerank_cost_usd > 0
      ? ` ($${telemetry.rerank_cost_usd.toFixed(telemetry.rerank_cost_usd < 0.0001 ? 6 : 4)})`
      : "";
  const rerankPart = telemetry.reranker_enabled
    ? ` + ${formatDurationMs(telemetry.rerank_ms)} reranking${rerankCost}`
    : telemetry.rerank_timed_out
      ? ` + ${formatDurationMs(telemetry.rerank_ms)} rerank timed out`
      : " · reranking off";
  const tokensPart =
    telemetry.context_tokens && telemetry.context_tokens > 0
      ? ` · ${telemetry.context_tokens} context tokens`
      : "";
  return `${modeLabel} found passages in ${formatDurationMs(telemetry.total_ms)} (${formatDurationMs(telemetry.embed_ms)} reading question + ${formatDurationMs(telemetry.db_search_ms)} searching${rerankPart}${tokensPart}).`;
}

export function createSideConfig(
  overrides?: Partial<SidePipelineConfig>
): SidePipelineConfig {
  return {
    ...DEFAULT_SIDE_PIPELINE_CONFIG,
    ...overrides,
  };
}

export function createCleanBaselineSideConfig(): SidePipelineConfig {
  return createSideConfig({
    use_reranker: false,
    hydrate_parents: false,
    include_metadata_headers: false,
    use_custom_instructions: false,
    custom_instructions: null,
    fts_mode: "strict_only",
    fts_length_norm: false,
  });
}

function normalizeRerankerModel(model: RerankerModel | null | undefined): RerankerModel | null {
  if (!model || model === DEFAULT_RERANKER_MODEL) {
    return null;
  }
  return model;
}

function normalizeLlmRerankerModel(
  rerankerModel: RerankerModel | null | undefined,
  llmModel: string | null | undefined
): string | null {
  if (rerankerModel !== "llm_listwise") {
    return null;
  }
  if (!llmModel || llmModel === DEFAULT_LLM_RERANKER_MODEL) {
    return null;
  }
  return llmModel;
}

function shortLlmModelId(modelId: string): string {
  const slashIdx = modelId.indexOf("/");
  return slashIdx >= 0 ? modelId.slice(slashIdx + 1) : modelId;
}

export function formatRerankerModelShort(
  model: string | null | undefined,
  llmModel?: string | null
): string {
  const effective = model || DEFAULT_RERANKER_MODEL;
  if (effective === "llm_listwise" && llmModel) {
    return `LLM (${shortLlmModelId(llmModel)})`;
  }
  const matched = RERANKER_MODELS.find((item) => item.id === effective);
  return matched ? matched.shortLabel : effective;
}

export function areSideConfigsEqual(
  a: SidePipelineConfig,
  b: SidePipelineConfig
): boolean {
  return (
    a.retrieval_mode === b.retrieval_mode &&
    a.use_reranker === b.use_reranker &&
    normalizeRerankerModel(a.reranker_model) === normalizeRerankerModel(b.reranker_model) &&
    normalizeLlmRerankerModel(a.reranker_model, a.llm_reranker_model) ===
      normalizeLlmRerankerModel(b.reranker_model, b.llm_reranker_model) &&
    a.top_k === b.top_k &&
    a.max_context_tokens === b.max_context_tokens &&
    a.hydrate_parents === b.hydrate_parents &&
    a.rerank_target === b.rerank_target &&
    (a.parent_score_aggregation ?? "max") === (b.parent_score_aggregation ?? "max") &&
    a.rrf_k === b.rrf_k &&
    a.dense_weight === b.dense_weight &&
    a.sparse_weight === b.sparse_weight &&
    a.fts_mode === b.fts_mode &&
    a.fts_length_norm === b.fts_length_norm &&
    a.candidate_multiplier === b.candidate_multiplier &&
    a.min_candidates === b.min_candidates &&
    a.rerank_pool_size === b.rerank_pool_size &&
    a.strict_citations === b.strict_citations &&
    a.context_order === b.context_order &&
    a.include_metadata_headers === b.include_metadata_headers &&
    (a.use_custom_instructions ?? true) === (b.use_custom_instructions ?? true) &&
    ((a.use_custom_instructions ?? true) ? (a.custom_instructions ?? "").trim() : "") ===
      ((b.use_custom_instructions ?? true) ? (b.custom_instructions ?? "").trim() : "") &&
    a.temperature === b.temperature &&
    a.max_tokens === b.max_tokens
  );
}

export function countNonDefaultFields(cfg: SidePipelineConfig): number {
  let count = 0;
  if (cfg.retrieval_mode !== DEFAULT_SIDE_PIPELINE_CONFIG.retrieval_mode) count += 1;
  if (cfg.use_reranker !== DEFAULT_SIDE_PIPELINE_CONFIG.use_reranker) count += 1;
  if (normalizeRerankerModel(cfg.reranker_model) !== null) count += 1;
  if (normalizeLlmRerankerModel(cfg.reranker_model, cfg.llm_reranker_model) !== null) count += 1;
  if (cfg.top_k !== DEFAULT_SIDE_PIPELINE_CONFIG.top_k) count += 1;
  if (cfg.max_context_tokens !== DEFAULT_SIDE_PIPELINE_CONFIG.max_context_tokens) count += 1;
  if (cfg.hydrate_parents !== DEFAULT_SIDE_PIPELINE_CONFIG.hydrate_parents) count += 1;
  if (cfg.rerank_target !== DEFAULT_SIDE_PIPELINE_CONFIG.rerank_target) count += 1;
  if (
    (cfg.parent_score_aggregation ?? "max") !==
    DEFAULT_SIDE_PIPELINE_CONFIG.parent_score_aggregation
  ) {
    count += 1;
  }
  if (cfg.rrf_k !== DEFAULT_SIDE_PIPELINE_CONFIG.rrf_k) count += 1;
  if (cfg.dense_weight !== DEFAULT_SIDE_PIPELINE_CONFIG.dense_weight) count += 1;
  if (cfg.sparse_weight !== DEFAULT_SIDE_PIPELINE_CONFIG.sparse_weight) count += 1;
  if (cfg.fts_mode !== DEFAULT_SIDE_PIPELINE_CONFIG.fts_mode) count += 1;
  if (cfg.fts_length_norm !== DEFAULT_SIDE_PIPELINE_CONFIG.fts_length_norm) count += 1;
  if (cfg.candidate_multiplier !== DEFAULT_SIDE_PIPELINE_CONFIG.candidate_multiplier) count += 1;
  if (cfg.min_candidates !== DEFAULT_SIDE_PIPELINE_CONFIG.min_candidates) count += 1;
  if (cfg.rerank_pool_size !== DEFAULT_SIDE_PIPELINE_CONFIG.rerank_pool_size) count += 1;
  if (cfg.strict_citations !== DEFAULT_SIDE_PIPELINE_CONFIG.strict_citations) count += 1;
  if (cfg.context_order !== DEFAULT_SIDE_PIPELINE_CONFIG.context_order) count += 1;
  if (cfg.include_metadata_headers !== DEFAULT_SIDE_PIPELINE_CONFIG.include_metadata_headers) count += 1;
  if ((cfg.use_custom_instructions ?? true) !== true) {
    count += 1;
  } else if ((cfg.custom_instructions ?? "").trim().length > 0) {
    count += 1;
  }
  if (cfg.temperature !== DEFAULT_SIDE_PIPELINE_CONFIG.temperature) count += 1;
  if (cfg.max_tokens !== DEFAULT_SIDE_PIPELINE_CONFIG.max_tokens) count += 1;
  return count;
}

export function formatRetrievalModeShort(mode: RetrievalMode): string {
  switch (mode) {
    case "hybrid_rrf":
      return "Hybrid RRF";
    case "dense_only":
      return "Dense";
    case "sparse_only":
      return "Sparse";
  }
}

function formatOrderShort(order: ContextOrder): string {
  switch (order) {
    case "relevance":
      return "Relevance";
    case "document_order":
      return "Doc";
    case "lost_in_middle":
      return "Middle";
  }
}

function formatFtsModeShort(mode: FtsMode): string {
  switch (mode) {
    case "strict_only":
      return "Strict Only";
    case "strict_with_or_fallback":
      return "Strict+OR";
    case "always_or":
      return "Always OR";
  }
}

function formatParentAggShort(mode: ParentScoreAggregation): string {
  switch (mode) {
    case "max":
      return "Max";
    case "sum":
      return "Sum";
    case "rrf_bonus":
      return "RRF Bonus";
  }
}

export function describePipelineDiffs(
  rawA: SidePipelineConfig | null | undefined,
  rawB: SidePipelineConfig | null | undefined
): string[] {
  if (!rawA || !rawB) {
    return [];
  }
  const diffs: string[] = [];

  if (rawA.retrieval_mode !== rawB.retrieval_mode) {
    diffs.push(
      `${formatRetrievalModeShort(rawA.retrieval_mode)} vs ${formatRetrievalModeShort(rawB.retrieval_mode)}`
    );
  }
  if (rawA.use_reranker !== rawB.use_reranker) {
    diffs.push(`Rerank ${rawA.use_reranker ? "ON" : "OFF"} vs ${rawB.use_reranker ? "ON" : "OFF"}`);
  } else if (
    rawA.use_reranker &&
    (normalizeRerankerModel(rawA.reranker_model) !== normalizeRerankerModel(rawB.reranker_model) ||
      normalizeLlmRerankerModel(rawA.reranker_model, rawA.llm_reranker_model) !==
        normalizeLlmRerankerModel(rawB.reranker_model, rawB.llm_reranker_model))
  ) {
    const bothLlm =
      rawA.reranker_model === "llm_listwise" && rawB.reranker_model === "llm_listwise";
    const llmA = bothLlm
      ? (rawA.llm_reranker_model ?? DEFAULT_LLM_RERANKER_MODEL)
      : normalizeLlmRerankerModel(rawA.reranker_model, rawA.llm_reranker_model);
    const llmB = bothLlm
      ? (rawB.llm_reranker_model ?? DEFAULT_LLM_RERANKER_MODEL)
      : normalizeLlmRerankerModel(rawB.reranker_model, rawB.llm_reranker_model);
    diffs.push(
      `Reranker: ${formatRerankerModelShort(rawA.reranker_model, llmA)} vs ${formatRerankerModelShort(rawB.reranker_model, llmB)}`
    );
  }
  if (rawA.top_k !== rawB.top_k) {
    diffs.push(`Top-K ${rawA.top_k} vs ${rawB.top_k}`);
  }
  if (rawA.max_context_tokens !== rawB.max_context_tokens) {
    const labelA = rawA.max_context_tokens ? `${rawA.max_context_tokens}t` : "Off";
    const labelB = rawB.max_context_tokens ? `${rawB.max_context_tokens}t` : "Off";
    diffs.push(`Budget ${labelA} vs ${labelB}`);
  }
  if (rawA.hydrate_parents !== rawB.hydrate_parents) {
    diffs.push(
      `Hydration ${rawA.hydrate_parents ? "ON" : "OFF"} vs ${rawB.hydrate_parents ? "ON" : "OFF"}`
    );
  }
  if (rawA.rerank_target !== rawB.rerank_target) {
    diffs.push(
      `Rerank ${rawA.rerank_target === "child" ? "Child" : "Parent"} vs ${rawB.rerank_target === "child" ? "Child" : "Parent"}`
    );
  }
  const aggA = rawA.parent_score_aggregation ?? "max";
  const aggB = rawB.parent_score_aggregation ?? "max";
  if (aggA !== aggB) {
    diffs.push(`Parent Agg ${formatParentAggShort(aggA)} vs ${formatParentAggShort(aggB)}`);
  }
  if (rawA.strict_citations !== rawB.strict_citations) {
    diffs.push(
      `Citations ${rawA.strict_citations ? "Strict" : "Free"} vs ${rawB.strict_citations ? "Strict" : "Free"}`
    );
  }
  if (rawA.context_order !== rawB.context_order) {
    diffs.push(
      `Order: ${formatOrderShort(rawA.context_order)} vs ${formatOrderShort(rawB.context_order)}`
    );
  }
  if (rawA.include_metadata_headers !== rawB.include_metadata_headers) {
    diffs.push(
      `Headers ${rawA.include_metadata_headers ? "ON" : "OFF"} vs ${rawB.include_metadata_headers ? "ON" : "OFF"}`
    );
  }
  const useA = rawA.use_custom_instructions ?? true;
  const useB = rawB.use_custom_instructions ?? true;
  const instA = (rawA.custom_instructions ?? "").trim();
  const instB = (rawB.custom_instructions ?? "").trim();
  if (useA !== useB) {
    diffs.push(`Doc Rules ${useA ? "ON" : "OFF"} vs ${useB ? "ON" : "OFF"}`);
  } else if (useA && instA !== instB) {
    diffs.push("Prompt A vs B");
  }
  if (rawA.temperature !== rawB.temperature) {
    diffs.push(`Temp ${rawA.temperature} vs ${rawB.temperature}`);
  }
  if (rawA.max_tokens !== rawB.max_tokens) {
    diffs.push(`Max Tok ${rawA.max_tokens} vs ${rawB.max_tokens}`);
  }
  if (rawA.rrf_k !== rawB.rrf_k) {
    diffs.push(`RRF k ${rawA.rrf_k} vs ${rawB.rrf_k}`);
  }
  if (rawA.dense_weight !== rawB.dense_weight || rawA.sparse_weight !== rawB.sparse_weight) {
    diffs.push(
      `Weights ${rawA.dense_weight}/${rawA.sparse_weight} vs ${rawB.dense_weight}/${rawB.sparse_weight}`
    );
  }
  if (rawA.fts_mode !== rawB.fts_mode) {
    diffs.push(
      `FTS ${formatFtsModeShort(rawA.fts_mode)} vs ${formatFtsModeShort(rawB.fts_mode)}`
    );
  }
  if (rawA.fts_length_norm !== rawB.fts_length_norm) {
    diffs.push(`FTS Norm ${rawA.fts_length_norm ? "ON" : "OFF"} vs ${rawB.fts_length_norm ? "ON" : "OFF"}`);
  }
  if (
    rawA.candidate_multiplier !== rawB.candidate_multiplier ||
    rawA.min_candidates !== rawB.min_candidates
  ) {
    diffs.push("Pool Size A≠B");
  }
  if ((rawA.rerank_pool_size ?? null) !== (rawB.rerank_pool_size ?? null)) {
    const labelA = rawA.rerank_pool_size ? String(rawA.rerank_pool_size) : "Auto";
    const labelB = rawB.rerank_pool_size ? String(rawB.rerank_pool_size) : "Auto";
    diffs.push(`Rerank Pool ${labelA} vs ${labelB}`);
  }

  return diffs;
}

export function describeActiveCustomizations(
  rawA: SidePipelineConfig | null | undefined,
  rawB: SidePipelineConfig | null | undefined
): string[] {
  const a = rawA ?? DEFAULT_SIDE_PIPELINE_CONFIG;
  const b = rawB ?? DEFAULT_SIDE_PIPELINE_CONFIG;
  const pills = describePipelineDiffs(a, b);

  if (a.retrieval_mode === b.retrieval_mode && a.retrieval_mode !== "hybrid_rrf") {
    pills.push(formatRetrievalModeShort(a.retrieval_mode));
  }
  if (a.use_reranker === b.use_reranker && !a.use_reranker) {
    pills.push("Rerank OFF");
  } else if (
    a.use_reranker &&
    b.use_reranker &&
    normalizeRerankerModel(a.reranker_model) === normalizeRerankerModel(b.reranker_model) &&
    normalizeLlmRerankerModel(a.reranker_model, a.llm_reranker_model) ===
      normalizeLlmRerankerModel(b.reranker_model, b.llm_reranker_model) &&
    normalizeRerankerModel(a.reranker_model) !== null
  ) {
    pills.push(
      `Reranker: ${formatRerankerModelShort(
        a.reranker_model,
        normalizeLlmRerankerModel(a.reranker_model, a.llm_reranker_model)
      )}`
    );
  }
  if (a.top_k === b.top_k && a.top_k !== DEFAULT_SIDE_PIPELINE_CONFIG.top_k) {
    pills.push(`Top-K ${a.top_k}`);
  }
  if (a.max_context_tokens === b.max_context_tokens && a.max_context_tokens !== null) {
    pills.push(`Budget ${a.max_context_tokens}t`);
  }
  if (a.hydrate_parents === b.hydrate_parents && !a.hydrate_parents) {
    pills.push("Hydration OFF");
  }
  if (a.rerank_target === b.rerank_target && a.rerank_target !== "child") {
    pills.push("Rerank Parent");
  }
  const aggA = a.parent_score_aggregation ?? "max";
  const aggB = b.parent_score_aggregation ?? "max";
  if (aggA === aggB && aggA !== "max") {
    pills.push(`Parent Agg ${formatParentAggShort(aggA)}`);
  }
  if (a.strict_citations === b.strict_citations && !a.strict_citations) {
    pills.push("Free Citations");
  }
  if (a.context_order === b.context_order && a.context_order !== "relevance") {
    pills.push(`Order: ${formatOrderShort(a.context_order)}`);
  }
  if (a.include_metadata_headers === b.include_metadata_headers && !a.include_metadata_headers) {
    pills.push("Headers OFF");
  }
  const useA = a.use_custom_instructions ?? true;
  const useB = b.use_custom_instructions ?? true;
  if (!useA && !useB) {
    pills.push("Doc Rules OFF");
  } else if (useA && useB) {
    const instA = (a.custom_instructions ?? "").trim();
    const instB = (b.custom_instructions ?? "").trim();
    if (instA.length > 0 && instA === instB) {
      pills.push("Custom Prompt");
    }
  }
  if (a.temperature === b.temperature && a.temperature !== DEFAULT_SIDE_PIPELINE_CONFIG.temperature) {
    pills.push(`Temp ${a.temperature}`);
  }
  if (a.max_tokens === b.max_tokens && a.max_tokens !== DEFAULT_SIDE_PIPELINE_CONFIG.max_tokens) {
    pills.push(`Max Tok ${a.max_tokens}`);
  }
  if (a.rrf_k === b.rrf_k && a.rrf_k !== DEFAULT_SIDE_PIPELINE_CONFIG.rrf_k) {
    pills.push(`RRF k ${a.rrf_k}`);
  }
  if (
    a.dense_weight === b.dense_weight &&
    a.sparse_weight === b.sparse_weight &&
    (a.dense_weight !== DEFAULT_SIDE_PIPELINE_CONFIG.dense_weight ||
      a.sparse_weight !== DEFAULT_SIDE_PIPELINE_CONFIG.sparse_weight)
  ) {
    pills.push(`Weights ${a.dense_weight}/${a.sparse_weight}`);
  }
  if (a.candidate_multiplier === b.candidate_multiplier && a.candidate_multiplier !== null) {
    pills.push(`Pool ×${a.candidate_multiplier}`);
  }
  if (a.min_candidates === b.min_candidates && a.min_candidates !== null) {
    pills.push(`Min Cand ${a.min_candidates}`);
  }
  if (
    (a.rerank_pool_size ?? null) === (b.rerank_pool_size ?? null) &&
    a.rerank_pool_size !== null &&
    a.rerank_pool_size !== undefined
  ) {
    pills.push(`Rerank Pool ${a.rerank_pool_size}`);
  }
  if (a.fts_mode === b.fts_mode && a.fts_mode !== "strict_with_or_fallback") {
    pills.push(`FTS ${formatFtsModeShort(a.fts_mode)}`);
  }
  if (a.fts_length_norm === b.fts_length_norm && a.fts_length_norm) {
    pills.push("FTS Norm ON");
  }

  return pills;
}

export function resolveArenaMode(params: {
  indexAId: string;
  indexBId: string;
  modelA: string;
  modelB: string;
  configA: SidePipelineConfig;
  configB: SidePipelineConfig;
}): ArenaMode {
  const { indexAId, indexBId, modelA, modelB, configA, configB } = params;
  if (areSideConfigsEqual(configA, configB)) {
    if (indexAId === indexBId && modelA !== modelB) {
      return "model_comparison";
    }
    if (indexAId !== indexBId && modelA === modelB) {
      return "strategy_comparison";
    }
  }
  return "ablation";
}
