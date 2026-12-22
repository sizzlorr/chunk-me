import { BarChart3, Cpu, Layers, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ArenaBenchmarksResponse,
  BenchmarkBucket,
  InstructionsFilter,
} from "../../api/types";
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
                <span>
                  Avg Total: {formatDurationMs(row.avg_total_ms)}
                </span>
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
              <span className="font-mono text-xs text-emerald-300">
                Total Spend: ${row.total_cost_usd.toFixed(4)}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function SessionBenchmarks({ documentId, refreshKey }: SessionBenchmarksProps) {
  const [benchmarks, setBenchmarks] = useState<ArenaBenchmarksResponse | null>(null);
  const [filter, setFilter] = useState<InstructionsFilter>("all");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const loadedDocIdRef = useRef<string | null>(null);

  useEffect(() => {
    setFilter("all");
  }, [documentId]);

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
        const res = await apiClient.getArenaBenchmarks(documentId, filter);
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
  }, [documentId, refreshKey, filter]);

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

  const totalAllRuns = (benchmarks?.baseline_runs ?? 0) + (benchmarks?.prompted_runs ?? 0);
  if (!benchmarks || (benchmarks.total_runs === 0 && totalAllRuns === 0 && filter === "all")) {
    return (
      <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-4 text-center text-sm text-slate-500">
        Run at least one Arena comparison to populate session benchmarks.
      </div>
    );
  }

  const filterOptions: Array<{ id: InstructionsFilter; label: string }> = [
    { id: "all", label: "All" },
    { id: "baseline", label: "Baseline" },
    { id: "prompted", label: "With Doc Rules" },
  ];

  return (
    <div className="space-y-4">
      <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
            <span>Session Overview</span>
          </div>
          {(benchmarks.prompted_runs ?? 0) > 0 && (
            <span className="rounded-full bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] font-medium text-cyan-200">
              {benchmarks.prompted_runs} prompted
            </span>
          )}
        </div>

        <div
          role="group"
          aria-label="Filter benchmarks by document instructions"
          className="grid grid-cols-3 gap-1 rounded-lg border border-slate-800 bg-slate-950/70 p-0.5 text-[11px]"
        >
          {filterOptions.map((opt) => (
            <button
              key={opt.id}
              type="button"
              aria-pressed={filter === opt.id}
              onClick={() => setFilter(opt.id)}
              className={`rounded-md px-1.5 py-1 font-medium transition ${
                filter === opt.id
                  ? "bg-indigo-500/20 text-indigo-200 ring-1 ring-indigo-500/40"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-3 gap-2 text-xs">
          <div className="w-full rounded-lg border border-slate-800/80 bg-slate-950/60 p-2">
            <div className="text-[11px] text-slate-400">Total Runs</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-slate-100">
              {benchmarks.total_runs}
            </div>
          </div>
          <div className="w-full rounded-lg border border-slate-800/80 bg-slate-950/60 p-2">
            <div className="text-[11px] text-slate-400">Judged</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-indigo-200">
              {benchmarks.judged_runs}
            </div>
          </div>
          <div className="w-full rounded-lg border border-slate-800/80 bg-slate-950/60 p-2">
            <div className="text-[11px] text-slate-400">Spend</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-emerald-300">
              ${benchmarks.total_cost_usd.toFixed(4)}
            </div>
          </div>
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

      {benchmarks.total_runs === 0 && filter !== "all" ? (
        <p className="rounded-xl border border-dashed border-slate-800/80 bg-slate-900/20 px-3 py-2.5 text-xs text-slate-400">
          {filter === "baseline"
            ? "No baseline runs yet. Switch to All or With Doc Rules to view existing runs."
            : "No runs with document rules yet. Switch to All or Baseline to view existing runs."}
        </p>
      ) : benchmarks.models.length > 0 ? (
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
