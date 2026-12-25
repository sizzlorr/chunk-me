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
      <div className="flex items-center gap-1.5 text-[13px] font-medium text-[var(--text-secondary)]">
        {icon === "models" ? (
          <Cpu className="h-3.5 w-3.5 text-[var(--side-a)]" />
        ) : (
          <Layers className="h-3.5 w-3.5 text-[var(--side-b)]" />
        )}
        <span>{title}</span>
      </div>

      <ul className="divide-y divide-[var(--border-subtle)] rounded-xl bg-[var(--bg-surface)] px-3.5">
        {buckets.map((row) => {
          const displayLabel = formatLabel ? formatLabel(row.label) : row.label;
          const avgFaith =
            row.avg_faithfulness !== null ? Math.round(row.avg_faithfulness * 100) : null;
          const avgRel = row.avg_relevancy !== null ? Math.round(row.avg_relevancy * 100) : null;

          return (
            <li key={row.label} className="space-y-2 py-3 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-sm font-medium text-[var(--text-primary)]">
                  {displayLabel}
                </span>
                <Tooltip align="right" position="top" content={trialsTooltip}>
                  <span className="shrink-0 cursor-help rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] tabular-nums text-[var(--side-a)] transition-colors hover:bg-[var(--bg-hover)]">
                    {row.wins}W · {row.ties}T · {row.losses}L ({row.trials})
                  </span>
                </Tooltip>
              </div>

              <div className="grid grid-cols-2 gap-1.5 text-xs text-[var(--text-muted)]">
                <Tooltip
                  align="left"
                  position="top"
                  content="Average time until the answer starts appearing. Lower feels more responsive."
                >
                  <span className="cursor-help hover:text-[var(--text-primary)]">
                    Avg TTFT:{" "}
                    <span className="font-mono tabular-nums text-[var(--text-secondary)]">
                      {row.avg_ttft_ms !== null ? formatDurationMs(row.avg_ttft_ms) : "—"}
                    </span>
                  </span>
                </Tooltip>
                <span>
                  Avg Total:{" "}
                  <span className="font-mono tabular-nums text-[var(--text-secondary)]">
                    {formatDurationMs(row.avg_total_ms)}
                  </span>
                </span>
                <Tooltip
                  align="left"
                  position="top"
                  content="Average accuracy score — how consistently answers stick to facts from your document."
                >
                  <span className="cursor-help hover:text-[var(--text-primary)]">
                    Faithfulness:{" "}
                    <span className="font-mono tabular-nums text-[var(--text-secondary)]">
                      {avgFaith !== null ? `${avgFaith}%` : "—"}
                    </span>
                  </span>
                </Tooltip>
                <Tooltip
                  align="right"
                  position="top"
                  content="Average relevance score — how directly and completely answers address your questions."
                >
                  <span className="cursor-help hover:text-[var(--text-primary)]">
                    Relevancy:{" "}
                    <span className="font-mono tabular-nums text-[var(--text-secondary)]">
                      {avgRel !== null ? `${avgRel}%` : "—"}
                    </span>
                  </span>
                </Tooltip>
              </div>
              <div className="text-xs text-[var(--text-muted)]">
                Total Spend:{" "}
                <span className="font-mono tabular-nums text-[var(--status-success)]">
                  ${row.total_cost_usd.toFixed(4)}
                </span>
              </div>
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
      <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-4 text-center text-sm text-[var(--text-muted)]">
        Select a document to view session benchmarks.
      </div>
    );
  }

  if (loading && (!benchmarks || benchmarks.document_id !== documentId)) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl bg-[var(--bg-surface)] p-6 text-xs text-[var(--text-muted)]">
        <Loader2 className="h-4 w-4 animate-spin text-[var(--accent-primary)]" />
        <span>Aggregating session benchmarks...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl bg-[var(--status-danger-soft)] p-4 text-xs text-[var(--status-danger)]">
        {error}
      </div>
    );
  }

  const totalAllRuns = (benchmarks?.baseline_runs ?? 0) + (benchmarks?.prompted_runs ?? 0);
  if (!benchmarks || (benchmarks.total_runs === 0 && totalAllRuns === 0 && filter === "all")) {
    return (
      <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-4 text-center text-sm text-[var(--text-muted)]">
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
      <div className="space-y-3 rounded-xl bg-[var(--bg-surface)] p-3.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-[13px] font-medium text-[var(--text-secondary)]">
            <BarChart3 className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
            <span>Session Overview</span>
          </div>
          {(benchmarks.prompted_runs ?? 0) > 0 && (
            <span className="rounded-full bg-[var(--side-a-soft)] px-2 py-0.5 text-[10px] font-medium text-[var(--side-a)]">
              <span className="font-mono tabular-nums">{benchmarks.prompted_runs}</span> prompted
            </span>
          )}
        </div>

        <div
          role="group"
          aria-label="Filter benchmarks by document instructions"
          className="grid grid-cols-3 gap-1 rounded-lg bg-[var(--bg-surface-elevated)] p-0.5 text-[11px]"
        >
          {filterOptions.map((opt) => (
            <button
              key={opt.id}
              type="button"
              aria-pressed={filter === opt.id}
              onClick={() => setFilter(opt.id)}
              className={`rounded-md px-1.5 py-1 font-medium transition ${
                filter === opt.id
                  ? "bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-3 divide-x divide-[var(--border-subtle)] border-y border-[var(--border-subtle)] py-2.5 text-xs">
          <div className="pr-2">
            <div className="text-[11px] text-[var(--text-muted)]">Total Runs</div>
            <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-[var(--text-primary)]">
              {benchmarks.total_runs}
            </div>
          </div>
          <div className="px-2">
            <div className="text-[11px] text-[var(--text-muted)]">Judged</div>
            <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-[var(--side-b)]">
              {benchmarks.judged_runs}
            </div>
          </div>
          <div className="pl-2">
            <div className="text-[11px] text-[var(--text-muted)]">Spend</div>
            <div className="mt-0.5 font-mono text-sm font-semibold tabular-nums text-[var(--status-success)]">
              ${benchmarks.total_cost_usd.toFixed(4)}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--text-muted)]">
          <span>
            Models:{" "}
            <span className="font-mono tabular-nums text-[var(--text-secondary)]">
              {benchmarks.mode_counts.model_comparison}
            </span>
          </span>
          <span>
            Strategies:{" "}
            <span className="font-mono tabular-nums text-[var(--text-secondary)]">
              {benchmarks.mode_counts.strategy_comparison}
            </span>
          </span>
          <span>
            Ablations:{" "}
            <span className="font-mono tabular-nums text-[var(--text-secondary)]">
              {benchmarks.mode_counts.ablation}
            </span>
          </span>
        </div>
      </div>

      {benchmarks.total_runs === 0 && filter !== "all" ? (
        <p className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2.5 text-xs text-[var(--text-muted)]">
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
        <p className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-2.5 text-xs text-[var(--text-muted)]">
          Model Leaderboard tracks <span className="text-[var(--text-primary)]">Model A vs B</span>{" "}
          comparisons so shared models in Strategy or Ablation runs are not double-counted.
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
