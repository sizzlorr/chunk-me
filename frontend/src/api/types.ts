export type SessionRole = "demo" | "admin";

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  session_id: string;
  role: SessionRole;
}

export type EmbeddingProvider = "gemini" | "openrouter";
export type TableFormat = "markdown" | "key_value";

export interface RecursiveConfig {
  strategy: "recursive";
  chunk_size: number;
  chunk_overlap: number;
  separators: string[];
  contextual_prefix?: boolean;
  embedding_provider?: EmbeddingProvider;
  strip_headers_footers?: boolean;
  normalize_dot_leaders?: boolean;
  table_format?: TableFormat;
  include_figures?: boolean;
}

export interface ParentChildConfig {
  strategy: "parent_child";
  parent_chunk_size: number;
  parent_overlap?: number;
  child_chunk_size: number;
  child_overlap: number;
  contextual_prefix?: boolean;
  embedding_provider?: EmbeddingProvider;
  strip_headers_footers?: boolean;
  normalize_dot_leaders?: boolean;
  table_format?: TableFormat;
  include_figures?: boolean;
}

export interface SemanticConfig {
  strategy: "semantic";
  breakpoint_threshold: number;
  min_chunk_size: number;
  max_chunk_size?: number | null;
  probe_window_threshold?: number | null;
  probe_window_tokens?: number | null;
  chunk_overlap?: number | null;
  contextual_prefix?: boolean;
  embedding_provider?: EmbeddingProvider;
  strip_headers_footers?: boolean;
  normalize_dot_leaders?: boolean;
  table_format?: TableFormat;
  include_figures?: boolean;
}

export interface MarkdownConfig {
  strategy: "markdown";
  headers_to_split_on: string[];
  max_chunk_size: number;
  chunk_overlap?: number | null;
  strip_headers: boolean;
  repeat_section_header?: boolean;
  contextual_prefix?: boolean;
  embedding_provider?: EmbeddingProvider;
  strip_headers_footers?: boolean;
  normalize_dot_leaders?: boolean;
  table_format?: TableFormat;
  include_figures?: boolean;
}

export type ChunkingConfig =
  | RecursiveConfig
  | ParentChildConfig
  | SemanticConfig
  | MarkdownConfig;

export type ChunkingStrategy = ChunkingConfig["strategy"];

export type IndexStatus = "pending" | "running" | "ready" | "failed";

export interface IndexJobStatus {
  id: string;
  document_id: string;
  config_hash: string;
  name?: string | null;
  strategy: ChunkingStrategy;
  config: ChunkingConfig;
  status: IndexStatus;
  total_chunks: number;
  embedded_chunks: number;
  error_message: string | null;
  created_at: string;
}

export type ConfidenceTier = "high" | "medium" | "low";

export interface DocumentFeatures {
  char_count: number;
  word_count: number;
  token_count: number;
  page_count: number;
  paragraph_count: number;
  avg_paragraph_tokens: number;
  header_count: number;
  header_density_per_1k_tokens: number;
  max_header_depth: number;
  code_block_count: number;
  code_ratio: number;
  table_line_count: number;
  table_ratio: number;
  list_item_count: number;
  bold_subheading_count?: number;
  max_section_tokens?: number;
  max_code_block_tokens?: number;
  paragraph_token_p95?: number;
  late_code_ratio?: number;
  has_mixed_code_and_prose?: boolean;
  header_footer_blocks_stripped?: number;
  header_footer_samples?: string[];
  dot_leader_line_count?: number;
  dot_leader_char_ratio?: number;
  figure_count?: number;
  figure_samples?: string[];
  sample_zones?: string[];
  detected_format: "pdf" | "markdown" | "text";
  sample_excerpts: string[];
}

export interface ProfilerRecommendation {
  recommended_config: ChunkingConfig;
  reasoning: string;
  confidence: number;
  confidence_tier?: ConfidenceTier;
  calibration_factors?: string[];
  risk_warnings?: string[];
  alternative_config?: ChunkingConfig | null;
  used_fallback: boolean;
}

export type QuestionCategory =
  | "fact_lookup"
  | "multi_chunk_synthesis"
  | "tail_retrieval"
  | "comparison"
  | "abstention_probe";

export interface SuggestedQuestion {
  question: string;
  category: QuestionCategory;
  rationale: string;
}

export interface SuggestQuestionsResponse {
  document_id: string;
  questions: SuggestedQuestion[];
  model: string;
  cached: boolean;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  content_type: string;
  byte_size: number;
  sha256: string;
  is_demo: boolean;
  session_id: string | null;
  has_cleaned_text?: boolean;
  figure_count?: number;
  features: DocumentFeatures | null;
  profiler_thread_id: string | null;
  custom_instructions?: string | null;
  created_at: string;
  indexes: IndexJobStatus[];
}

export interface UploadDocumentResponse {
  document: DocumentSummary;
  features: DocumentFeatures;
  recommendation: ProfilerRecommendation;
  thread_id: string;
}

export interface ProfilerStateResponse {
  document_id: string;
  thread_id: string;
  features: DocumentFeatures;
  recommendation: ProfilerRecommendation;
}

export type ArenaMode = "model_comparison" | "strategy_comparison" | "ablation";
export type ArenaSide = "a" | "b";
export type RetrievalMode = "hybrid_rrf" | "dense_only" | "sparse_only";
export type FtsMode = "strict_only" | "strict_with_or_fallback" | "always_or";
export type RerankTarget = "child" | "parent";
export type ParentScoreAggregation = "max" | "sum" | "rrf_bonus";
export type RerankerModel =
  | "ms-marco-MiniLM-L-12-v2"
  | "ms-marco-TinyBERT-L-2-v2"
  | "ce-esci-MiniLM-L12-v2"
  | "ms-marco-MultiBERT-L-12"
  | "llm_listwise";

export interface RerankerModelOption {
  id: RerankerModel;
  label: string;
  shortLabel: string;
  kind: "onnx" | "llm";
  hint: string;
}

export const RERANKER_MODELS: readonly RerankerModelOption[] = [
  {
    id: "ms-marco-MiniLM-L-12-v2",
    label: "MiniLM-L12 (Fast Default)",
    shortLabel: "MiniLM-L12",
    kind: "onnx",
    hint: "Fast 512-token ONNX prose cross-encoder (~34 MB, pre-baked).",
  },
  {
    id: "ms-marco-TinyBERT-L-2-v2",
    label: "TinyBERT-L2 (Ultra-Fast)",
    shortLabel: "TinyBERT-L2",
    kind: "onnx",
    hint: "Ultra-lightweight 512-token ONNX latency baseline (~4 MB).",
  },
  {
    id: "ce-esci-MiniLM-L12-v2",
    label: "ESCI-MiniLM (Structured)",
    shortLabel: "ESCI-MiniLM",
    kind: "onnx",
    hint: "ONNX model trained on structured attribute and product matching.",
  },
  {
    id: "ms-marco-MultiBERT-L-12",
    label: "MultiBERT (Multilingual)",
    shortLabel: "MultiBERT",
    kind: "onnx",
    hint: "Multilingual ONNX cross-encoder for non-English documents.",
  },
  {
    id: "llm_listwise",
    label: "LLM Listwise (Table-Aware)",
    shortLabel: "LLM Listwise",
    kind: "llm",
    hint: "Structured LLM listwise ranking (1500 tok/passage, table-aware, uses AI budget).",
  },
];

export type ContextOrder = "relevance" | "document_order" | "lost_in_middle";
export type EvalRubric = "standard" | "no_citations" | "abstention";

export interface ModelCatalogItem {
  id: string;
  label: string;
  provider: "gemini" | "openrouter";
  input_cost_per_1m: number;
  output_cost_per_1m: number;
  context_window: number;
  available: boolean;
  supports_temperature?: boolean;
}

export interface SidePipelineConfig {
  retrieval_mode: RetrievalMode;
  use_reranker: boolean;
  reranker_model: RerankerModel | null;
  llm_reranker_model?: string | null;
  top_k: number;
  max_context_tokens: number | null;
  hydrate_parents: boolean;
  rerank_target: RerankTarget;
  parent_score_aggregation: ParentScoreAggregation;
  rrf_k: number;
  dense_weight: number;
  sparse_weight: number;
  fts_mode: FtsMode;
  fts_length_norm: boolean;
  candidate_multiplier: number | null;
  min_candidates: number | null;
  rerank_pool_size: number | null;
  strict_citations: boolean;
  context_order: ContextOrder;
  include_metadata_headers: boolean;
  use_custom_instructions?: boolean;
  custom_instructions?: string | null;
  temperature: number;
  max_tokens: number;
}

export interface ArenaStreamRequest {
  document_id: string;
  mode: ArenaMode;
  query: string;
  index_a_id: string;
  index_b_id?: string | null;
  model_a: string;
  model_b?: string | null;
  top_k: number;
  use_reranker: boolean;
  rrf_k?: number;
  temperature?: number;
  judge_model?: string | null;
  run_eval?: boolean;
  expect_abstention?: boolean;
  custom_instructions?: string | null;
  config_a?: SidePipelineConfig | null;
  config_b?: SidePipelineConfig | null;
  batch_id?: string | null;
  batch_index?: number | null;
  batch_size?: number | null;
}

export interface ArenaRetrySideRequest {
  side: ArenaSide;
  model?: string | null;
  temperature?: number | null;
  judge_model?: string | null;
  run_eval?: boolean | null;
  expect_abstention?: boolean | null;
  config?: SidePipelineConfig | null;
}

export interface ChunkMetadata {
  start_char?: number;
  end_char?: number;
  is_figure?: boolean;
  figure_id?: string;
  figure_db_id?: string;
  nearby_caption?: string | null;
  vision_described?: boolean;
  [key: string]: unknown;
}

export interface RetrievedChunk {
  chunk_id: string;
  source_chunk_id: string;
  parent_chunk_id: string | null;
  chunk_level: "standard" | "parent" | "child";
  chunk_index: number;
  content: string;
  matched_excerpt: string | null;
  token_count: number;
  page_number: number | null;
  section_path: string | null;
  dense_score: number | null;
  sparse_score: number | null;
  rrf_score: number;
  rerank_score: number | null;
  raw_rank: number;
  final_rank: number;
  matched_child_count?: number;
  metadata_json?: ChunkMetadata;
}

export interface RetrievalTelemetry {
  embed_ms: number;
  db_search_ms: number;
  rerank_ms: number;
  total_ms: number;
  dense_candidates: number;
  sparse_candidates: number;
  fused_candidates: number;
  hydrated_candidates: number;
  reranker_enabled: boolean;
  rerank_candidates?: number;
  reranker_model?: string | null;
  llm_reranker_model?: string | null;
  reranker_max_length?: number | null;
  rerank_timed_out?: boolean;
  rerank_input_tokens?: number;
  rerank_output_tokens?: number;
  rerank_cost_usd?: number;
  strategy: string;
  retrieval_mode?: RetrievalMode;
  hydration_enabled?: boolean;
  context_tokens?: number;
}

export interface RetrievalSnapshot {
  chunks: RetrievedChunk[];
  near_miss_chunks?: RetrievedChunk[];
  telemetry: RetrievalTelemetry;
}

export interface SideMetrics {
  side: ArenaSide;
  model: string;
  ttft_ms: number | null;
  total_ms: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  error: string | null;
  finish_reason?: string | null;
}

export interface CitationCheckResult {
  cited_indices: number[];
  valid_indices: number[];
  invalid_indices: number[];
  total_citations: number;
  has_citations: boolean;
  syntax_accuracy: number;
}

export interface SideEvalScore {
  faithfulness: number;
  answer_relevancy: number;
  citation_accuracy: number;
  notes: string;
  citation_check: CitationCheckResult;
  abstained?: boolean | null;
}

export interface ArenaEvalResult {
  side_a: SideEvalScore;
  side_b: SideEvalScore;
  winner: ArenaSide | "tie";
  reasoning: string;
  judge_model: string;
  eval_ms: number;
  used_fallback: boolean;
  fallback_reason?: string | null;
  rubric?: EvalRubric;
}

export interface ArenaRunRead {
  id: string;
  document_id: string;
  mode: ArenaMode;
  query: string;
  index_a_id: string;
  index_b_id: string | null;
  model_a: string;
  model_b: string;
  retrieval_a: RetrievalSnapshot;
  retrieval_b: RetrievalSnapshot | null;
  response_a: string;
  response_b: string;
  metrics_a: SideMetrics;
  metrics_b: SideMetrics;
  eval_result: ArenaEvalResult | null;
  config_a?: SidePipelineConfig | null;
  config_b?: SidePipelineConfig | null;
  batch_id?: string | null;
  batch_index?: number | null;
  batch_size?: number | null;
  langfuse_trace_id?: string | null;
  langfuse_trace_url?: string | null;
  created_at: string;
}

export interface BenchmarkBucket {
  label: string;
  trials: number;
  wins: number;
  ties: number;
  losses: number;
  avg_ttft_ms: number | null;
  avg_total_ms: number;
  avg_faithfulness: number | null;
  avg_relevancy: number | null;
  total_cost_usd: number;
}

export interface ArenaModeCounts {
  model_comparison: number;
  strategy_comparison: number;
  ablation: number;
}

export type InstructionsFilter = "all" | "baseline" | "prompted";

export interface ArenaBenchmarksResponse {
  document_id: string;
  total_runs: number;
  judged_runs: number;
  baseline_runs?: number;
  prompted_runs?: number;
  total_cost_usd: number;
  mode_counts: ArenaModeCounts;
  models: BenchmarkBucket[];
  strategies: BenchmarkBucket[];
}

export interface ActiveCitationPreview {
  runId: string;
  side: ArenaSide;
  citationIndex: number;
  chunk: RetrievedChunk | null;
}

export interface AdminBudgetSummary {
  allowed: boolean;
  spent_usd: number;
  cap_usd: number;
  remaining_usd: number;
  date_utc: string;
}

export interface AdminUsageResponse {
  budget: AdminBudgetSummary;
  active_session_documents: number;
  active_sessions: number;
  demo_documents: number;
  total_arena_runs: number;
  generated_at: string;
}

export type FailureBucketName =
  | "reranker_demotion"
  | "cutoff_miss"
  | "retrieval_or_chunking_miss"
  | "synthesis_or_citation_error"
  | "abstention_error";

export interface FailureTaxonomyCounts {
  reranker_demotion: number;
  cutoff_miss: number;
  retrieval_or_chunking_miss: number;
  synthesis_or_citation_error: number;
  abstention_error: number;
  total_failures: number;
}

export interface FailureTaxonomySummary {
  side_a: FailureTaxonomyCounts;
  side_b: FailureTaxonomyCounts;
  combined: FailureTaxonomyCounts;
}

export interface BenchmarkReportRunEntry {
  id: string;
  document_id?: string | null;
  mode: ArenaMode;
  query: string;
  suite_key?: string | null;
  suite_label?: string | null;
  batch_id?: string | null;
  batch_index?: number | null;
  batch_size?: number | null;
  index_a_id?: string | null;
  index_b_id?: string | null;
  model_a: string;
  model_b: string;
  retrieval_a?: RetrievalSnapshot | null;
  retrieval_b?: RetrievalSnapshot | null;
  response_a: string;
  response_b: string;
  metrics_a: SideMetrics;
  metrics_b: SideMetrics;
  eval_result?: ArenaEvalResult | null;
  config_a?: SidePipelineConfig | null;
  config_b?: SidePipelineConfig | null;
  langfuse_trace_id?: string | null;
  langfuse_trace_url?: string | null;
  created_at?: string | null;
  category?: string | null;
  expect_abstention?: boolean;
  expected_pages?: number[];
  expected_facts?: string[];
}

export interface BenchmarkReportPayload {
  schema_version: 1;
  side_a_label?: string | null;
  side_b_label?: string | null;
  runs: BenchmarkReportRunEntry[];
}

export interface BenchmarkReportRunTag {
  run_id: string;
  category?: string | null;
  expect_abstention?: boolean;
  expected_pages?: number[];
  expected_facts?: string[];
  suite_key?: string | null;
  suite_label?: string | null;
}

export interface BenchmarkReportCreate {
  title: string;
  slug?: string | null;
  document_filename?: string | null;
  is_public?: boolean;
  conclusions_md?: string;
  experiment_meta?: Record<string, unknown>;
  side_a_label?: string | null;
  side_b_label?: string | null;
  arena_run_ids?: string[] | null;
  run_tags?: BenchmarkReportRunTag[];
  payload?: BenchmarkReportPayload | null;
}

export interface BenchmarkReportUpdate {
  title?: string | null;
  slug?: string | null;
  is_public?: boolean | null;
  conclusions_md?: string | null;
  experiment_meta?: Record<string, unknown> | null;
}

export interface BenchmarkReportSummary {
  id: string;
  slug: string | null;
  is_public: boolean;
  is_owner: boolean;
  title: string;
  document_filename: string;
  experiment_meta: Record<string, unknown>;
  run_count: number;
  total_cost_usd: number;
  failure_taxonomy: FailureTaxonomySummary;
  created_at: string;
  updated_at: string;
}

export interface BenchmarkReportDetail extends BenchmarkReportSummary {
  payload: BenchmarkReportPayload;
  conclusions_md: string;
}

export interface ProdPublishConfigResponse {
  enabled: boolean;
  target_base_url: string | null;
  has_default_passcode: boolean;
}

export interface PublishToProdRequest {
  passcode?: string | null;
  slug?: string | null;
  is_public?: boolean;
  overwrite_existing?: boolean;
}

export interface PublishToProdResponse {
  id: string;
  slug: string | null;
  is_public: boolean;
  target_base_url: string;
  remote_url: string;
  action: "created" | "updated";
}

export type PresetKind = "chunking" | "pipeline";

interface BaseConfigPreset {
  id: string;
  name: string;
  description: string;
  is_public: boolean;
  is_owner: boolean;
  created_at: string;
  updated_at: string;
}

export interface ChunkingPreset extends BaseConfigPreset {
  kind: "chunking";
  config: ChunkingConfig;
}

export interface PipelinePreset extends BaseConfigPreset {
  kind: "pipeline";
  config: SidePipelineConfig;
}

export type ConfigPreset = ChunkingPreset | PipelinePreset;

export interface ChunkingPresetCreate {
  kind: "chunking";
  name: string;
  description?: string;
  is_public?: boolean;
  config: ChunkingConfig;
}

export interface PipelinePresetCreate {
  kind: "pipeline";
  name: string;
  description?: string;
  is_public?: boolean;
  config: SidePipelineConfig;
}

export type ConfigPresetCreate = ChunkingPresetCreate | PipelinePresetCreate;

export interface ConfigPresetUpdate {
  name?: string | null;
  description?: string | null;
  is_public?: boolean | null;
  config?: ChunkingConfig | SidePipelineConfig | null;
}

export interface VectorProjectionPoint {
  chunk_id: string;
  chunk_index: number;
  chunk_level: "standard" | "parent" | "child";
  x: number;
  y: number;
  page_number: number | null;
  section_path: string | null;
  token_count: number;
  snippet: string;
}

export interface QueryProjectionPoint {
  query: string;
  x: number;
  y: number;
}

export interface VectorProjectionResponse {
  document_id: string;
  index_id: string;
  strategy: string;
  total_embedded_chunks: number;
  projected_chunks: number;
  truncated: boolean;
  explained_variance_ratio: [number, number];
  points: VectorProjectionPoint[];
  query_point: QueryProjectionPoint | null;
  query_warning: string | null;
  cached: boolean;
}
