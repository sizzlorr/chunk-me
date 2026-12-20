import { AlertTriangle, ChevronDown, ChevronRight, Layers, Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import type { ArenaBatchStats, ArenaSetupSummary } from "./arenaFeedGroups";

interface ArenaBatchGroupCardProps {
  batchId: string;
  queryCount: number;
  stats: ArenaBatchStats;
  setup: ArenaSetupSummary;
  expanded: boolean;
  allChildrenExpanded: boolean;
  onToggleExpanded: () => void;
  onToggleAllChildren: () => void;
  children: ReactNode;
}

export function ArenaBatchGroupCard({
  batchId,
  queryCount,
  stats,
  setup,
  expanded,
  allChildrenExpanded,
  onToggleExpanded,
  onToggleAllChildren,
  children,
}: ArenaBatchGroupCardProps) {
  const progressLabel = stats.isStreaming
    ? `${queryCount} / ${stats.expectedSize} running`
    : `${queryCount} ${queryCount === 1 ? "query" : "queries"}`;
  const costLabel =
    stats.totalCostUsd > 0
      ? `$${stats.totalCostUsd.toFixed(stats.totalCostUsd < 0.01 ? 5 : 4)}`
      : null;

  return (
    <section
      data-batch-id={batchId}
      className="rounded-2xl border border-indigo-500/30 bg-slate-900/45 transition hover:border-indigo-400/45"
    >
      <div className="flex flex-col gap-2 px-4 py-3 md:flex-row md:items-center md:justify-between md:gap-4">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={onToggleExpanded}
          className="group flex min-w-0 flex-1 items-start gap-2.5 text-left"
        >
          {expanded ? (
            <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-indigo-300 transition group-hover:text-indigo-200" />
          ) : (
            <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-indigo-300 transition group-hover:text-indigo-200" />
          )}
          <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md border border-indigo-500/35 bg-indigo-500/15 text-indigo-300">
            {stats.isStreaming ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Layers className="h-3 w-3" />
            )}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-slate-100 group-hover:text-white">
                Batch Run
              </span>
              <span className="rounded-full border border-indigo-500/35 bg-indigo-500/15 px-2 py-0.5 font-mono text-[11px] font-medium text-indigo-200">
                {progressLabel}
              </span>
            </div>
            <p className="mt-0.5 truncate font-mono text-[11px] text-slate-400">
              {setup.modeLabel} · {setup.comparisonLabel}
              {setup.timestampLabel ? ` · ${setup.timestampLabel}` : ""}
            </p>
          </div>
        </button>

        <div className="flex flex-wrap items-center justify-end gap-1.5 text-[11px]">
          {stats.judged > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-800 bg-slate-950/80 px-2.5 py-0.5 font-mono">
              <span className="text-cyan-300">A {stats.winsA}</span>
              <span className="text-slate-600">/</span>
              <span className="text-slate-300">Tie {stats.ties}</span>
              <span className="text-slate-600">/</span>
              <span className="text-indigo-300">B {stats.winsB}</span>
            </span>
          )}
          {stats.errors > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 font-mono font-medium text-rose-300">
              <AlertTriangle className="h-3 w-3" />
              <span>{stats.errors} err</span>
            </span>
          )}
          {costLabel && (
            <span className="rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 font-mono text-emerald-300">
              {costLabel}
            </span>
          )}
        </div>
      </div>

      {expanded && (
        <div className="space-y-2.5 border-t border-slate-800/80 px-3 pb-3 pt-2.5 sm:px-4">
          {queryCount > 1 && (
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[10px] uppercase tracking-wider text-slate-500">
                {stats.judged}/{queryCount} judged
              </span>
              <button
                type="button"
                onClick={onToggleAllChildren}
                className="rounded-md border border-slate-800 bg-slate-950/70 px-2 py-0.5 text-[11px] font-medium text-slate-400 transition hover:border-cyan-500/40 hover:text-cyan-200"
              >
                {allChildrenExpanded ? "Collapse all queries" : "Expand all queries"}
              </button>
            </div>
          )}
          <div className="space-y-2.5 border-l-2 border-indigo-500/25 pl-3">{children}</div>
        </div>
      )}
    </section>
  );
}
