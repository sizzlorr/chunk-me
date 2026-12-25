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
      className={`rounded-[20px] bg-[var(--bg-pane)] shadow-[var(--shadow-pane)] transition ${
        expanded ? "" : "hover:bg-[var(--bg-surface)]"
      }`}
    >
      <div className="flex flex-col gap-2 px-4 py-3.5 md:flex-row md:items-center md:justify-between md:gap-4">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={onToggleExpanded}
          className="group flex min-w-0 flex-1 cursor-pointer items-start gap-2.5 text-left"
        >
          {expanded ? (
            <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-[var(--text-muted)] transition group-hover:text-[var(--text-primary)]" />
          ) : (
            <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-[var(--text-muted)] transition group-hover:text-[var(--text-primary)]" />
          )}
          <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent-primary)]">
            {stats.isStreaming ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Layers className="h-3.5 w-3.5" />
            )}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
              <span className="font-sans text-sm font-semibold text-[var(--text-primary)]">
                Batch Run
              </span>
              <span className="font-mono text-xs tabular-nums text-[var(--text-muted)]">
                {progressLabel}
              </span>
            </div>
            <p className="mt-0.5 truncate font-sans text-xs text-[var(--text-muted)]">
              {setup.modeLabel} · {setup.comparisonLabel}
              {setup.timestampLabel ? ` · ${setup.timestampLabel}` : ""}
            </p>
          </div>
        </button>

        <div className="flex flex-wrap items-center justify-end gap-2.5 text-xs">
          {stats.judged > 0 && (
            <span className="inline-flex items-center gap-1.5 font-mono tabular-nums text-[var(--text-secondary)]">
              <span className="inline-flex items-center gap-1">
                <span aria-hidden="true" className="h-2 w-2 rounded-full bg-[var(--side-a)]" />
                {stats.winsA}
              </span>
              <span className="text-[var(--text-muted)]">/</span>
              <span className="text-[var(--text-muted)]">Tie {stats.ties}</span>
              <span className="text-[var(--text-muted)]">/</span>
              <span className="inline-flex items-center gap-1">
                <span aria-hidden="true" className="h-2 w-2 rounded-full bg-[var(--side-b)]" />
                {stats.winsB}
              </span>
            </span>
          )}
          {stats.errors > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[var(--status-danger-soft)] px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--status-danger)]">
              <AlertTriangle className="h-3 w-3" />
              <span>{stats.errors} err</span>
            </span>
          )}
          {costLabel && (
            <>
              <span aria-hidden="true" className="text-[var(--border-strong)]">
                ·
              </span>
              <span className="font-mono tabular-nums text-[var(--text-muted)]">{costLabel}</span>
            </>
          )}
        </div>
      </div>

      {expanded && (
        <div className="space-y-2.5 border-t border-[var(--border-subtle)] px-3 pb-3.5 pt-3 sm:px-4">
          {queryCount > 1 && (
            <div className="flex items-center justify-between gap-2 px-1">
              <span className="font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
                {stats.judged}/{queryCount} judged
              </span>
              <button
                type="button"
                onClick={onToggleAllChildren}
                className="cursor-pointer rounded-full border border-[var(--border-strong)] bg-transparent px-2.5 py-0.5 text-[11px] font-medium text-[var(--text-secondary)] transition hover:border-[var(--accent-primary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                {allChildrenExpanded ? "Collapse all queries" : "Expand all queries"}
              </button>
            </div>
          )}
          <div className="space-y-2">{children}</div>
        </div>
      )}
    </section>
  );
}
