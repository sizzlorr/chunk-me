import type { ChunkingConfig, ChunkingStrategy } from "../../../api/types";

export interface EmbeddingProviderAvailability {
  gemini: boolean;
  openrouter: boolean;
}

export const DEFAULT_RECURSIVE_SEPARATORS = ["\n\n", "\n", ". ", " ", ""];

export const DEFAULT_CONFIGS: Record<ChunkingStrategy, ChunkingConfig> = {
  recursive: {
    strategy: "recursive",
    chunk_size: 512,
    chunk_overlap: 64,
    separators: [...DEFAULT_RECURSIVE_SEPARATORS],
    contextual_prefix: false,
  },
  parent_child: {
    strategy: "parent_child",
    parent_chunk_size: 1200,
    parent_overlap: 0,
    child_chunk_size: 256,
    child_overlap: 32,
    contextual_prefix: false,
  },
  semantic: {
    strategy: "semantic",
    breakpoint_threshold: 0.75,
    min_chunk_size: 128,
    max_chunk_size: null,
    probe_window_threshold: null,
    probe_window_tokens: null,
    chunk_overlap: null,
    contextual_prefix: false,
  },
  markdown: {
    strategy: "markdown",
    headers_to_split_on: ["#", "##", "###"],
    max_chunk_size: 800,
    chunk_overlap: null,
    strip_headers: false,
    repeat_section_header: false,
    contextual_prefix: false,
  },
};

export const ATX_HEADER_OPTIONS = ["#", "##", "###", "####", "#####", "######"];

export function parseSeparatorsInput(raw: string): string[] | null {
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed) || parsed.length === 0) {
      return null;
    }
    if (!parsed.every((item): item is string => typeof item === "string")) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function validateConfig(config: ChunkingConfig): string | null {
  switch (config.strategy) {
    case "recursive":
      if (config.chunk_size < 32 || config.chunk_size > 8192) {
        return "chunk_size must be between 32 and 8192 tokens.";
      }
      if (config.chunk_overlap < 0 || config.chunk_overlap >= config.chunk_size) {
        return "chunk_overlap must be >= 0 and strictly less than chunk_size.";
      }
      if (config.separators.length === 0) {
        return "separators must contain at least one separator string.";
      }
      return null;
    case "parent_child":
      if (
        (config.parent_overlap ?? 0) < 0 ||
        (config.parent_overlap ?? 0) >= config.parent_chunk_size
      ) {
        return "parent_overlap must be >= 0 and strictly less than parent_chunk_size.";
      }
      if (config.child_overlap < 0 || config.child_overlap >= config.child_chunk_size) {
        return "child_overlap must be strictly less than child_chunk_size.";
      }
      if (config.child_chunk_size >= config.parent_chunk_size) {
        return "child_chunk_size must be strictly less than parent_chunk_size.";
      }
      return null;
    case "semantic":
      if (config.breakpoint_threshold < 0.1 || config.breakpoint_threshold > 0.99) {
        return "breakpoint_threshold must be between 0.10 and 0.99.";
      }
      if (config.min_chunk_size < 16 || config.min_chunk_size > 4096) {
        return "min_chunk_size must be between 16 and 4096 tokens.";
      }
      if (
        config.max_chunk_size !== null &&
        config.max_chunk_size !== undefined &&
        (config.max_chunk_size < 64 ||
          config.max_chunk_size > 8192 ||
          config.min_chunk_size > config.max_chunk_size)
      ) {
        return "max_chunk_size must be between 64 and 8192 tokens and >= min_chunk_size.";
      }
      if (
        config.probe_window_threshold !== null &&
        config.probe_window_threshold !== undefined &&
        (config.probe_window_threshold < 0 || config.probe_window_threshold > 10000)
      ) {
        return "probe_window_threshold must be between 0 and 10000 sentences.";
      }
      if (
        config.probe_window_tokens !== null &&
        config.probe_window_tokens !== undefined &&
        (config.probe_window_tokens < 16 || config.probe_window_tokens > 512)
      ) {
        return "probe_window_tokens must be between 16 and 512 tokens.";
      }
      if (
        config.chunk_overlap !== null &&
        config.chunk_overlap !== undefined &&
        (config.chunk_overlap < 0 ||
          config.chunk_overlap > 4096 ||
          (config.max_chunk_size !== null &&
            config.max_chunk_size !== undefined &&
            config.chunk_overlap >= config.max_chunk_size))
      ) {
        return "chunk_overlap must be between 0 and 4096 and strictly less than max_chunk_size.";
      }
      return null;
    case "markdown":
      if (config.headers_to_split_on.length === 0) {
        return "Select at least one Markdown header level.";
      }
      if (config.max_chunk_size < 64 || config.max_chunk_size > 8192) {
        return "max_chunk_size must be between 64 and 8192 tokens.";
      }
      if (
        config.chunk_overlap !== null &&
        config.chunk_overlap !== undefined &&
        (config.chunk_overlap < 0 ||
          config.chunk_overlap > 4096 ||
          config.chunk_overlap >= config.max_chunk_size)
      ) {
        return "chunk_overlap must be between 0 and 4096 and strictly less than max_chunk_size.";
      }
      return null;
  }
}
