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
