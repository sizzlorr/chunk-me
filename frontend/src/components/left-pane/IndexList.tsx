import { AlertCircle, CheckCircle2, Layers, Loader2, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { apiClient } from "../../api/client";
import type { ChunkingConfig, DocumentSummary, IndexJobStatus } from "../../api/types";
import { StrategyForm } from "./StrategyForm";

interface IndexListProps {
  document: DocumentSummary;
  onIndexUpdated: (updated: IndexJobStatus) => void;
  onAddStrategy: (config: ChunkingConfig) => Promise<void>;
  addingStrategy: boolean;
  onDeleteIndex: (indexId: string) => void;
  deletingIndexId: string | null;
  onRetryIndex?: (indexId: string) => void;
  retryingIndexId?: string | null;
}

const DEFAULT_SECOND_STRATEGY: ChunkingConfig = {
  strategy: "recursive",
  chunk_size: 512,
  chunk_overlap: 64,
  separators: ["\n\n", "\n", ". ", " ", ""],
};

function describeConfig(config: ChunkingConfig): string {
  switch (config.strategy) {
    case "recursive":
      return `size=${config.chunk_size}, overlap=${config.chunk_overlap}`;
    case "parent_child":
      return `parent=${config.parent_chunk_size}, child=${config.child_chunk_size}`;
    case "semantic":
      return `threshold=${config.breakpoint_threshold}, min=${config.min_chunk_size}`;
    case "markdown":
      return `${config.headers_to_split_on.join(" ")} · max=${config.max_chunk_size}`;
  }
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
}: IndexListProps) {
  const [showAddForm, setShowAddForm] = useState(false);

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

    const timer = window.setInterval(() => {
      void Promise.all(
        activeIds.map(async (id) => {
          try {
            const latest = await apiClient.getIndexStatus(id);
            if (!cancelled) {
              onIndexUpdated(latest);
            }
          } catch {
            // keep polling silently on transient blips
          }
        })
      );
    }, 1000);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeJobIdsKey, onIndexUpdated]);

  useEffect(() => {
    setShowAddForm(false);
  }, [document.id]);

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between">
        <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
          <Layers className="h-3.5 w-3.5 text-cyan-400" />
          <span>Indexed Strategies ({document.indexes.length})</span>
        </h3>
        {!document.is_demo && !document.profiler_thread_id && (
          <button
            type="button"
            onClick={() => setShowAddForm((prev) => !prev)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs font-medium text-cyan-300 transition hover:border-cyan-500/50 hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" />
            <span>Add Strategy</span>
          </button>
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
            onSubmit={async (cfg) => {
              await onAddStrategy(cfg);
              setShowAddForm(false);
            }}
            onCancel={() => setShowAddForm(false)}
          />
        </div>
      )}

      {document.indexes.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-800 px-3 py-2 text-[13px] text-slate-500">
          {document.profiler_thread_id
            ? "No indexes created yet. Approve the Profiler recommendation to start indexing."
            : "No indexes yet. Click Add Strategy above to index this document."}
        </p>
      ) : (
        <ul className="space-y-2">
          {document.indexes.map((idx) => {
            const pct =
              idx.total_chunks > 0
                ? Math.min(100, Math.round((idx.embedded_chunks / idx.total_chunks) * 100))
                : 0;
            const isActiveJob = idx.status === "pending" || idx.status === "running";
            return (
              <li
                key={idx.id}
                className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 text-[13px]"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-slate-100">
                      {idx.strategy.replace("_", "-")}
                    </span>
                    <span className="font-mono text-[11px] text-slate-500">
                      #{idx.config_hash.slice(0, 8)}
                    </span>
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
                          : `${idx.embedded_chunks}/${idx.total_chunks || "?"}`}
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
                  {describeConfig(idx.config)}
                </div>

                {(idx.status === "pending" || idx.status === "running") && (
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full bg-cyan-400 transition-all duration-300"
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                )}

                {idx.status === "failed" && idx.error_message && (
                  <p className="mt-1.5 text-xs text-rose-300">{idx.error_message}</p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
