import { BarChart3, Cpu, Layers, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, apiClient } from "../../api/client";
import type { ArenaBenchmarksResponse, BenchmarkBucket } from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import { Tooltip } from "../ui/Tooltip";

interface SessionBenchmarksProps {
  documentId: string | null;
  refreshKey: string;
}

function LeaderboardSection({
  title,
  icon,
  buckets,
  formatLabel,
  trialsTooltip,
}: {
  title: string;
  icon: "models" | "strategies";
  buckets: BenchmarkBucket[];
  formatLabel?: (label: string) => string;
  trialsTooltip: string;
}) {
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
        {icon === "models" ? (
          <Cpu className="h-3.5 w-3.5 text-cyan-400" />
        ) : (
          <Layers className="h-3.5 w-3.5 text-indigo-400" />
        )}
        <span>{title}</span>
      </div>

      <ul className="space-y-2.5">
        {buckets.map((row) => {
          const displayLabel = formatLabel ? formatLabel(row.label) : row.label;
          const avgFaith =
            row.avg_faithfulness !== null ? Math.round(row.avg_faithfulness * 100) : null;
          const avgRel = row.avg_relevancy !== null ? Math.round(row.avg_relevancy * 100) : null;

          return (
            <li
              key={row.label}
              className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-sm font-semibold text-slate-100">
                  {displayLabel}
                </span>
                <Tooltip align="right" position="top" content={trialsTooltip}>
                  <span className="shrink-0 cursor-help rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-cyan-300 transition-colors hover:border-slate-600">
                    {row.wins}W · {row.ties}T · {row.losses}L ({row.trials})
                  </span>
                </Tooltip>
              </div>

              <div className="grid grid-cols-2 gap-1.5 font-mono text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  content="Average time until the answer starts appearing. Lower feels more responsive."
                >
                  <span className="cursor-help hover:text-slate-200">
                    Avg TTFT: {row.avg_ttft_ms !== null ? formatDurationMs(row.avg_ttft_ms) : "—"}
                  </span>
                </Tooltip>
                <Tooltip
                  align="right"
                  position="top"
                  content="Average time to finish writing a complete answer."
                >
                  <span className="cursor-help hover:text-slate-200">
                    Avg Total: {formatDurationMs(row.avg_total_ms)}
                  </span>
                </Tooltip>
                <Tooltip
                  align="left"
                  position="top"
                  content="Average accuracy score — how consistently answers stick to facts from your document."
                >
                  <span className="cursor-help hover:text-slate-200">
                    Faithfulness: {avgFaith !== null ? `${avgFaith}%` : "—"}
                  </span>
                </Tooltip>
                <Tooltip
                  align="right"
                  position="top"
                  content="Average relevance score — how directly and completely answers address your questions."
                >
                  <span className="cursor-help hover:text-slate-200">
                    Relevancy: {avgRel !== null ? `${avgRel}%` : "—"}
                  </span>
                </Tooltip>
              </div>
              <Tooltip
                align="left"
                position="top"
                content="Total estimated spend (USD) across all trials in this leaderboard."
              >
                <span className="cursor-help font-mono text-xs text-emerald-300 hover:text-emerald-200">
                  Total Spend: ${row.total_cost_usd.toFixed(4)}
                </span>
              </Tooltip>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function SessionBenchmarks({ documentId, refreshKey }: SessionBenchmarksProps) {
  const [benchmarks, setBenchmarks] = useState<ArenaBenchmarksResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loadedDocIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (!documentId) {
      loadedDocIdRef.current = null;
      setBenchmarks(null);
      setLoading(false);
      setError(null);
      return;
    }

    let cancelled = false;
    if (loadedDocIdRef.current !== documentId) {
      setLoading(true);
    }
    setError(null);

    void (async () => {
      try {
        const res = await apiClient.getArenaBenchmarks(documentId);
        if (!cancelled) {
          loadedDocIdRef.current = documentId;
          setBenchmarks(res);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.detail : "Failed to load session benchmarks.");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [documentId, refreshKey]);

  if (!documentId) {
    return (
      <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-4 text-center text-sm text-slate-500">
        Select a document to view session benchmarks.
      </div>
    );
  }

  if (loading && (!benchmarks || benchmarks.document_id !== documentId)) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border border-slate-800 bg-slate-900/40 p-6 text-xs text-slate-400">
        <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
        <span>Aggregating session benchmarks...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-4 text-xs text-rose-200">
        {error}
      </div>
    );
  }

  if (!benchmarks || benchmarks.total_runs === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-4 text-center text-sm text-slate-500">
        Run at least one Arena comparison to populate session benchmarks.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
        <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
          <span>Session Overview</span>
        </div>
        <div className="grid grid-cols-3 gap-2 text-xs">
          <Tooltip
            align="left"
            position="bottom"
            className="w-full"
            content="Total persisted Arena comparisons for this document in your current session."
          >
            <div className="w-full cursor-help rounded-lg border border-slate-800/80 bg-slate-950/60 p-2 transition-colors hover:border-slate-700">
              <div className="text-[11px] text-slate-400">Total Runs</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-slate-100">
                {benchmarks.total_runs}
              </div>
            </div>
          </Tooltip>
          <Tooltip
            align="center"
            position="bottom"
            className="w-full"
            content="Comparisons graded by the AI judge."
          >
            <div className="w-full cursor-help rounded-lg border border-slate-800/80 bg-slate-950/60 p-2 transition-colors hover:border-slate-700">
              <div className="text-[11px] text-slate-400">Judged</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-indigo-200">
                {benchmarks.judged_runs}
              </div>
            </div>
          </Tooltip>
          <Tooltip
            align="right"
            position="bottom"
            className="w-full"
            content="Total estimated LLM spend across all persisted runs for this document."
          >
            <div className="w-full cursor-help rounded-lg border border-slate-800/80 bg-slate-950/60 p-2 transition-colors hover:border-slate-700">
              <div className="text-[11px] text-slate-400">Spend</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-emerald-300">
                ${benchmarks.total_cost_usd.toFixed(4)}
              </div>
            </div>
          </Tooltip>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px] text-slate-400">
          <span className="rounded border border-slate-800 bg-slate-950/70 px-2 py-0.5">
            Models: {benchmarks.mode_counts.model_comparison}
          </span>
          <span className="rounded border border-slate-800 bg-slate-950/70 px-2 py-0.5">
            Strategies: {benchmarks.mode_counts.strategy_comparison}
          </span>
          <span className="rounded border border-slate-800 bg-slate-950/70 px-2 py-0.5">
            Ablations: {benchmarks.mode_counts.ablation}
          </span>
        </div>
      </div>

      {benchmarks.models.length > 0 ? (
        <LeaderboardSection
          title="Model Leaderboard"
          icon="models"
          buckets={benchmarks.models}
          trialsTooltip="Wins (W), ties (T), losses (L), and total Model A vs B trials."
        />
      ) : (
        <p className="rounded-xl border border-dashed border-slate-800/80 bg-slate-900/20 px-3 py-2.5 text-xs text-slate-500">
          Model Leaderboard tracks <span className="text-slate-300">Model A vs B</span> comparisons
          so shared models in Strategy or Ablation runs are not double-counted.
        </p>
      )}

      {benchmarks.strategies.length > 0 && (
        <LeaderboardSection
          title="Strategy Leaderboard"
          icon="strategies"
          buckets={benchmarks.strategies}
          formatLabel={(label) => label.replace(/_/g, "-")}
          trialsTooltip="Wins (W), ties (T), losses (L), and total Strategy A vs B trials."
        />
      )}
    </div>
  );
}
