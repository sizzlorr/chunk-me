export type SessionRole = "demo" | "admin";

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  session_id: string;
  role: SessionRole;
}

export interface RecursiveConfig {
  strategy: "recursive";
  chunk_size: number;
  chunk_overlap: number;
  separators: string[];
}

export interface ParentChildConfig {
  strategy: "parent_child";
  parent_chunk_size: number;
  child_chunk_size: number;
  child_overlap: number;
}

export interface SemanticConfig {
  strategy: "semantic";
  breakpoint_threshold: number;
  min_chunk_size: number;
}

export interface MarkdownConfig {
  strategy: "markdown";
  headers_to_split_on: string[];
  max_chunk_size: number;
  strip_headers: boolean;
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
  strategy: ChunkingStrategy;
  config: ChunkingConfig;
  status: IndexStatus;
  total_chunks: number;
  embedded_chunks: number;
  error_message: string | null;
  created_at: string;
}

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
  detected_format: "pdf" | "markdown" | "text";
  sample_excerpts: string[];
}

export interface ProfilerRecommendation {
  recommended_config: ChunkingConfig;
  reasoning: string;
  confidence: number;
  used_fallback: boolean;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  content_type: string;
  byte_size: number;
  sha256: string;
  is_demo: boolean;
  session_id: string | null;
  features: DocumentFeatures | null;
  profiler_thread_id: string | null;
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

export type ArenaMode = "model_comparison" | "strategy_comparison";
export type ArenaSide = "a" | "b";

export interface ModelCatalogItem {
  id: string;
  label: string;
  provider: "gemini" | "openrouter";
  input_cost_per_1m: number;
  output_cost_per_1m: number;
  context_window: number;
  available: boolean;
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
  strategy: string;
}

export interface RetrievalSnapshot {
  chunks: RetrievedChunk[];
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
}

export interface ArenaEvalResult {
  side_a: SideEvalScore;
  side_b: SideEvalScore;
  winner: ArenaSide | "tie";
  reasoning: string;
  judge_model: string;
  eval_ms: number;
  used_fallback: boolean;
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
  langfuse_trace_id?: string | null;
  created_at: string;
}

export interface ActiveCitationPreview {
  runId: string;
  side: ArenaSide;
  citationIndex: number;
  chunk: RetrievedChunk | null;
}
