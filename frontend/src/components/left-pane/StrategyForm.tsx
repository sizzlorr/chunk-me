import { ChevronDown, Loader2, Play } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import type { ChunkingConfig, ChunkingStrategy } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";

interface StrategyFormProps {
  initialConfig: ChunkingConfig;
  submitLabel: string;
  submitting: boolean;
  onSubmit: (config: ChunkingConfig) => void;
  onCancel?: () => void;
}

const DEFAULT_CONFIGS: Record<ChunkingStrategy, ChunkingConfig> = {
  recursive: {
    strategy: "recursive",
    chunk_size: 512,
    chunk_overlap: 64,
    separators: ["\n\n", "\n", ". ", " ", ""],
  },
  parent_child: {
    strategy: "parent_child",
    parent_chunk_size: 1200,
    child_chunk_size: 256,
    child_overlap: 32,
  },
  semantic: {
    strategy: "semantic",
    breakpoint_threshold: 0.75,
    min_chunk_size: 128,
  },
  markdown: {
    strategy: "markdown",
    headers_to_split_on: ["#", "##", "###"],
    max_chunk_size: 800,
    strip_headers: false,
  },
};

const ATX_HEADER_OPTIONS = ["#", "##", "###", "####"];

function validateConfig(config: ChunkingConfig): string | null {
  switch (config.strategy) {
    case "recursive":
      if (config.chunk_size < 32 || config.chunk_size > 8192) {
        return "chunk_size must be between 32 and 8192 tokens.";
      }
      if (config.chunk_overlap < 0 || config.chunk_overlap >= config.chunk_size) {
        return "chunk_overlap must be >= 0 and strictly less than chunk_size.";
      }
      return null;
    case "parent_child":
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
      if (config.min_chunk_size < 16) {
        return "min_chunk_size must be at least 16 tokens.";
      }
      return null;
    case "markdown":
      if (config.headers_to_split_on.length === 0) {
        return "Select at least one Markdown header level.";
      }
      if (config.max_chunk_size < 64 || config.max_chunk_size > 8192) {
        return "max_chunk_size must be between 64 and 8192 tokens.";
      }
      return null;
  }
}

export function StrategyForm({
  initialConfig,
  submitLabel,
  submitting,
  onSubmit,
  onCancel,
}: StrategyFormProps) {
  const [config, setConfig] = useState<ChunkingConfig>(initialConfig);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setConfig(initialConfig);
    setError(null);
  }, [initialConfig]);

  function handleStrategyChange(nextStrategy: ChunkingStrategy) {
    if (nextStrategy === config.strategy) {
      return;
    }
    setConfig(
      nextStrategy === initialConfig.strategy
        ? initialConfig
        : structuredClone(DEFAULT_CONFIGS[nextStrategy])
    );
    setError(null);
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const validationError = validateConfig(config);
    if (validationError) {
      setError(validationError);
      return;
    }
    setError(null);
    onSubmit(config);
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <div>
        <label
          htmlFor="strategy-select"
          className="mb-1 block text-xs font-medium text-slate-400"
        >
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="Algorithm used to split document text into searchable passages before embedding into PostgreSQL pgvector."
          >
            <span className="cursor-help transition-colors hover:text-slate-200">
              Chunking Strategy
            </span>
          </Tooltip>
        </label>
        <div className="relative">
          <select
            id="strategy-select"
            value={config.strategy}
            onChange={(event) => handleStrategyChange(event.target.value as ChunkingStrategy)}
            className="w-full appearance-none rounded-lg border border-slate-700 bg-slate-950 py-2 pl-2.5 pr-8 text-[13px] text-slate-100 focus:border-cyan-500 focus:outline-none"
          >
            <option value="recursive">Recursive (Token-Bounded)</option>
            <option value="parent_child">Parent-Child Hydration</option>
            <option value="markdown">Markdown Header Hierarchy</option>
            <option value="semantic">Semantic Breakpoints</option>
          </select>
          <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
        </div>
      </div>

      {config.strategy === "recursive" && (
        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Maximum token length per chunk. Larger chunks preserve more context; smaller chunks give tighter retrieval precision."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Chunk Size (tokens)
              </span>
            </Tooltip>
            <input
              type="number"
              min={32}
              max={8192}
              value={config.chunk_size}
              onChange={(event) =>
                setConfig({ ...config, chunk_size: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-[13px] text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Tokens repeated between adjacent chunks so facts spanning a split boundary are not lost."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Overlap (tokens)
              </span>
            </Tooltip>
            <input
              type="number"
              min={0}
              max={4096}
              value={config.chunk_overlap}
              onChange={(event) =>
                setConfig({ ...config, chunk_overlap: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-[13px] text-slate-100"
            />
          </label>
        </div>
      )}

      {config.strategy === "parent_child" && (
        <div className="grid grid-cols-3 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Larger context window (tokens) hydrated and sent to the LLM once one of its child chunks matches."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Parent Size
              </span>
            </Tooltip>
            <input
              type="number"
              min={64}
              max={16384}
              value={config.parent_chunk_size}
              onChange={(event) =>
                setConfig({ ...config, parent_chunk_size: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-[13px] text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="center"
              position="top"
              focusable={false}
              content="Smaller chunk size (tokens) embedded and searched for high-precision dense + sparse matching."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Child Size
              </span>
            </Tooltip>
            <input
              type="number"
              min={32}
              max={4096}
              value={config.child_chunk_size}
              onChange={(event) =>
                setConfig({ ...config, child_chunk_size: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-[13px] text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Token overlap between consecutive child chunks inside the same parent passage."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">Overlap</span>
            </Tooltip>
            <input
              type="number"
              min={0}
              max={2048}
              value={config.child_overlap}
              onChange={(event) =>
                setConfig({ ...config, child_overlap: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-[13px] text-slate-100"
            />
          </label>
        </div>
      )}

      {config.strategy === "semantic" && (
        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Cosine-distance quantile (0.10–0.99) where topic shifts create a new chunk. Higher values produce fewer, larger chunks."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Breakpoint Quantile
              </span>
            </Tooltip>
            <input
              type="number"
              step="0.01"
              min={0.1}
              max={0.99}
              value={config.breakpoint_threshold}
              onChange={(event) =>
                setConfig({ ...config, breakpoint_threshold: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-[13px] text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Minimum tokens per semantic chunk — smaller adjacent segments are merged to avoid noisy fragments."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Min Chunk Size
              </span>
            </Tooltip>
            <input
              type="number"
              min={16}
              max={4096}
              value={config.min_chunk_size}
              onChange={(event) =>
                setConfig({ ...config, min_chunk_size: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-[13px] text-slate-100"
            />
          </label>
        </div>
      )}

      {config.strategy === "markdown" && (
        <div className="space-y-2.5">
          <div>
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              className="mb-1"
              content="ATX Markdown heading levels (# to ####) that start new logical sections while preserving section breadcrumbs."
            >
              <span className="cursor-help text-xs text-slate-400 transition-colors hover:text-slate-200">
                Split on Headers
              </span>
            </Tooltip>
            <div className="flex flex-wrap gap-1.5">
              {ATX_HEADER_OPTIONS.map((hdr) => {
                const active = config.headers_to_split_on.includes(hdr);
                return (
                  <button
                    key={hdr}
                    type="button"
                    onClick={() => {
                      const next = active
                        ? config.headers_to_split_on.filter((item) => item !== hdr)
                        : [...config.headers_to_split_on, hdr];
                      setConfig({ ...config, headers_to_split_on: next });
                    }}
                    className={`rounded-md border px-2.5 py-1 font-mono text-xs transition ${
                      active
                        ? "border-cyan-500/60 bg-cyan-500/20 text-cyan-200"
                        : "border-slate-700 bg-slate-950 text-slate-400 hover:border-slate-600"
                    }`}
                  >
                    {hdr}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-2 items-end gap-2">
            <label className="space-y-1 text-xs text-slate-400">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content="Upper token cap per section — oversized sections are recursively subdivided with overlap and header breadcrumbs."
              >
                <span className="cursor-help transition-colors hover:text-slate-200">
                  Max Chunk Size
                </span>
              </Tooltip>
              <input
                type="number"
                min={64}
                max={8192}
                value={config.max_chunk_size}
                onChange={(event) =>
                  setConfig({ ...config, max_chunk_size: Number(event.target.value) || 0 })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-[13px] text-slate-100"
              />
            </label>
            <label className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-[13px] text-slate-300">
              <input
                type="checkbox"
                checked={config.strip_headers}
                onChange={(event) => setConfig({ ...config, strip_headers: event.target.checked })}
                className="rounded border-slate-600 bg-slate-900 text-cyan-500"
              />
              <Tooltip
                align="right"
                position="top"
                focusable={false}
                content="Remove heading lines from chunk body text while keeping the full heading path in chunk metadata."
              >
                <span className="cursor-help transition-colors hover:text-white">
                  Strip headers
                </span>
              </Tooltip>
            </label>
          </div>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-2.5 py-1.5 text-[13px] text-rose-200"
        >
          {error}
        </div>
      )}

      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-cyan-500 px-3 py-2 text-[13px] font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-60"
        >
          {submitting ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span>Submitting...</span>
            </>
          ) : (
            <>
              <Play className="h-3.5 w-3.5" />
              <span>{submitLabel}</span>
            </>
          )}
        </button>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg border border-slate-700 px-3 py-2 text-[13px] text-slate-300 hover:bg-slate-800"
          >
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
