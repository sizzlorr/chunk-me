import { AlertCircle, CheckCircle2, Layers, Loader2, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { apiClient } from "../../api/client";
import type {
  ChunkingConfig,
  DocumentSummary,
  EmbeddingProvider,
  IndexJobStatus,
} from "../../api/types";
import { ProviderIcon } from "../center-pane/ModelSelect";
import { Tooltip } from "../ui/Tooltip";
import { StrategyForm, type EmbeddingProviderAvailability } from "./StrategyForm";

interface IndexListProps {
  document: DocumentSummary;
  onIndexUpdated: (updated: IndexJobStatus) => void;
  onAddStrategy: (config: ChunkingConfig) => Promise<void>;
  addingStrategy: boolean;
  onDeleteIndex: (indexId: string) => void;
  deletingIndexId: string | null;
  onRetryIndex?: (indexId: string) => void;
  retryingIndexId?: string | null;
  providerAvailability?: EmbeddingProviderAvailability;
}

const DEFAULT_SECOND_STRATEGY: ChunkingConfig = {
  strategy: "recursive",
  chunk_size: 512,
  chunk_overlap: 64,
  separators: ["\n\n", "\n", ". ", " ", ""],
};

function describeConfig(config: ChunkingConfig): string {
  const prefixTag = config.contextual_prefix ? " · +prefix" : "";
  switch (config.strategy) {
    case "recursive":
      return `size=${config.chunk_size}, overlap=${config.chunk_overlap}${prefixTag}`;
    case "parent_child": {
      const pOverlap = config.parent_overlap ? `, p_overlap=${config.parent_overlap}` : "";
      return `parent=${config.parent_chunk_size}${pOverlap}, child=${config.child_chunk_size}${prefixTag}`;
    }
    case "semantic": {
      const maxCap = config.max_chunk_size ? `, max=${config.max_chunk_size}` : "";
      return `threshold=${config.breakpoint_threshold}, min=${config.min_chunk_size}${maxCap}${prefixTag}`;
    }
    case "markdown":
      return `${config.headers_to_split_on.join(" ")} · max=${config.max_chunk_size}${prefixTag}`;
  }
}

function formatIndexError(
  rawError: string,
  provider: EmbeddingProvider = "gemini"
): { summary: string; hint: string; raw: string } {
  const lower = rawError.toLowerCase();
  const providerLabel = provider === "openrouter" ? "OpenRouter" : "Gemini";
  const keyName = provider === "openrouter" ? "OPENROUTER_API_KEY" : "GEMINI_API_KEY";

  if (
    lower.includes("429") ||
    lower.includes("resource_exhausted") ||
    lower.includes("quota") ||
    lower.includes("rate limit")
  ) {
    return {
      summary: `${providerLabel} embedding quota limit reached (HTTP 429).`,
      hint:
        provider === "gemini"
          ? "Large documents can exceed the free-tier per-minute limit. Wait ~60s and click Retry (completed batches stay cached), switch to OpenRouter embeddings, or use Recursive / Markdown chunking."
          : "Rate limit hit on OpenRouter embeddings. Wait ~60s and click Retry (completed batches stay cached).",
      raw: rawError,
    };
  }

  if (lower.includes("503") || lower.includes("unavailable") || lower.includes("overloaded")) {
    return {
      summary: `${providerLabel} embedding service is temporarily overloaded (HTTP 503).`,
      hint: "Wait a moment and click Retry.",
      raw: rawError,
    };
  }

  if (lower.includes("401") || lower.includes("403") || lower.includes("api_key")) {
    return {
      summary: `${providerLabel} API key was rejected or missing (HTTP 401/403).`,
      hint: `Verify ${keyName} configuration before retrying.`,
      raw: rawError,
    };
  }

  const capped = rawError.length > 160 ? `${rawError.slice(0, 157)}...` : rawError;
  return {
    summary: capped || "Indexing failed unexpectedly.",
    hint: "Click Retry or delete and re-add the strategy.",
    raw: rawError,
  };
}

export function IndexList({
  document,
  onIndexUpdated,
  onAddStrategy,
  addingStrategy,
  onDeleteIndex,
  deletingIndexId,
  onRetryIndex,
  retryingIndexId = null,
  providerAvailability = { gemini: true, openrouter: true },
}: IndexListProps) {
  const [showAddForm, setShowAddForm] = useState(false);
  const onIndexUpdatedRef = useRef(onIndexUpdated);
  onIndexUpdatedRef.current = onIndexUpdated;

  const activeJobIdsKey = document.indexes
    .filter((idx) => idx.status === "pending" || idx.status === "running")
    .map((idx) => idx.id)
    .sort()
    .join(",");

  useEffect(() => {
    if (!activeJobIdsKey) {
      return;
    }
    const activeIds = activeJobIdsKey.split(",");
    let cancelled = false;
    let timerId: number | undefined;

    const pollOnce = async () => {
      await Promise.all(
        activeIds.map(async (id) => {
          try {
            const latest = await apiClient.getIndexStatus(id);
            if (!cancelled) {
              onIndexUpdatedRef.current(latest);
            }
          } catch {
            // keep polling silently on transient blips
          }
        })
      );
      if (!cancelled) {
        timerId = window.setTimeout(() => {
          void pollOnce();
        }, 2000);
      }
    };

    timerId = window.setTimeout(() => {
      void pollOnce();
    }, 2000);

    return () => {
      cancelled = true;
      if (timerId !== undefined) {
        window.clearTimeout(timerId);
      }
    };
  }, [activeJobIdsKey]);

  useEffect(() => {
    setShowAddForm(false);
  }, [document.id]);

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between">
        <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
          <Layers className="h-3.5 w-3.5 text-cyan-400" />
          <span>Indexed Strategies</span>
          <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[11px] font-medium text-slate-400">
            {document.indexes.length}
          </span>
        </h3>
        {!document.is_demo && !document.profiler_thread_id && (
          <Tooltip
            align="right"
            position="bottom"
            focusable={false}
            content={showAddForm ? "Close add strategy form" : "Add chunking strategy"}
          >
            <button
              type="button"
              onClick={() => setShowAddForm((prev) => !prev)}
              aria-label={showAddForm ? "Close add strategy form" : "Add chunking strategy"}
              aria-expanded={showAddForm}
              className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-cyan-500/35 bg-cyan-500/10 text-cyan-300 transition hover:border-cyan-400/60 hover:bg-cyan-500/20"
            >
              <Plus
                className={`h-3.5 w-3.5 transition-transform duration-200 ${
                  showAddForm ? "rotate-45" : ""
                }`}
              />
            </button>
          </Tooltip>
        )}
      </div>

      {showAddForm && (
        <div className="rounded-xl border border-cyan-500/30 bg-slate-900/90 p-3">
          <div className="mb-2 text-sm font-semibold text-cyan-200">
            Add Another Chunking Strategy
          </div>
          <StrategyForm
            initialConfig={DEFAULT_SECOND_STRATEGY}
            submitLabel="Create & Index"
            submitting={addingStrategy}
            providerAvailability={providerAvailability}
            onSubmit={async (cfg) => {
              await onAddStrategy(cfg);
              setShowAddForm(false);
            }}
            onCancel={() => setShowAddForm(false)}
          />
        </div>
      )}

      {document.indexes.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-800 px-3 py-2 text-sm text-slate-400">
          {document.profiler_thread_id
            ? "No indexes created yet. Approve the Profiler recommendation to start indexing."
            : "No indexes yet. Click + above to index this document."}
        </p>
      ) : (
        <ul className="space-y-2">
          {document.indexes.map((idx) => {
            const pct =
              idx.total_chunks > 0
                ? Math.min(100, Math.round((idx.embedded_chunks / idx.total_chunks) * 100))
                : 0;
            const isActiveJob = idx.status === "pending" || idx.status === "running";
            const embProvider: EmbeddingProvider = idx.config.embedding_provider ?? "gemini";
            const embTooltip =
              embProvider === "openrouter"
                ? "Embedded with OpenRouter (openai/text-embedding-3-small · 768d)"
                : "Embedded with Google Gemini (gemini-embedding-001 · 768d)";
            return (
              <li
                key={idx.id}
                className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 text-sm"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Tooltip align="left" position="top" content={embTooltip}>
                      <span className="inline-flex cursor-help items-center">
                        <ProviderIcon provider={embProvider} />
                      </span>
                    </Tooltip>
                    <span className="font-semibold text-slate-100">
                      {idx.strategy.replace("_", "-")}
                    </span>
                    <Tooltip
                      align="left"
                      position="top"
                      content="Unique ID for these settings — helps tell setups apart and avoids indexing the same setup twice."
                    >
                      <span className="cursor-help font-mono text-[11px] text-slate-500 transition-colors hover:text-slate-300">
                        #{idx.config_hash.slice(0, 8)}
                      </span>
                    </Tooltip>
                  </div>

                  <div className="flex items-center gap-1.5">
                    {idx.status === "ready" && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" />
                        Ready ({idx.total_chunks})
                      </span>
                    )}
                    {isActiveJob && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-cyan-500/15 px-2 py-0.5 text-[11px] font-medium text-cyan-300">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        {idx.status === "pending"
                          ? "Queued"
                          : idx.total_chunks > 0
                            ? `${idx.embedded_chunks}/${idx.total_chunks}`
                            : idx.strategy === "semantic"
                              ? "Analyzing..."
                              : "Chunking..."}
                      </span>
                    )}
                    {idx.status === "failed" && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 px-2 py-0.5 text-[11px] font-medium text-rose-300">
                        <AlertCircle className="h-3 w-3" />
                        Failed
                      </span>
                    )}

                    {idx.status === "failed" && !document.is_demo && onRetryIndex && (
                      <button
                        type="button"
                        onClick={() => onRetryIndex(idx.id)}
                        disabled={retryingIndexId === idx.id || deletingIndexId === idx.id}
                        aria-label={`Retry ${idx.strategy} strategy`}
                        title="Retry failed indexing"
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-950/40 px-2 py-0.5 text-[11px] font-medium text-amber-200 transition hover:border-amber-400 hover:bg-amber-900/50 disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3 w-3 ${retryingIndexId === idx.id ? "animate-spin" : ""}`}
                        />
                        <span>Retry</span>
                      </button>
                    )}

                    {!document.is_demo && (
                      <button
                        type="button"
                        onClick={() => onDeleteIndex(idx.id)}
                        disabled={deletingIndexId === idx.id || isActiveJob}
                        aria-label={`Delete ${idx.strategy} strategy`}
                        title={
                          isActiveJob
                            ? "Wait for indexing to finish before deleting"
                            : "Delete strategy"
                        }
                        className="rounded-lg p-1 text-slate-500 transition hover:bg-rose-950/60 hover:text-rose-300 disabled:opacity-40"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                <div className="mt-1 font-mono text-xs text-slate-400">
                  <Tooltip
                    align="left"
                    position="top"
                    content="The settings used to split this document into searchable passages."
                  >
                    <span className="cursor-help transition-colors hover:text-slate-200">
                      {describeConfig(idx.config)}
                    </span>
                  </Tooltip>
                </div>

                {(idx.status === "pending" || idx.status === "running") && (
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full bg-cyan-400 transition-all duration-300"
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                )}

                {idx.status === "failed" && idx.error_message && (() => {
                  const formatted = formatIndexError(idx.error_message, embProvider);
                  return (
                    <div className="mt-2 overflow-hidden rounded-lg border border-rose-500/30 bg-rose-950/30 p-2.5 text-xs text-rose-200">
                      <p className="font-medium break-words">{formatted.summary}</p>
                      <p className="mt-0.5 text-xs leading-relaxed text-rose-200/80 break-words">
                        {formatted.hint}
                      </p>
                      <details className="mt-1.5">
                        <summary className="cursor-pointer text-xs text-rose-300/75 hover:text-rose-200">
                          Technical details
                        </summary>
                        <pre className="mt-1 max-h-28 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-950/70 p-2 font-mono text-xs text-rose-200/85">
                          {formatted.raw}
                        </pre>
                      </details>
                    </div>
                  );
                })()}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
