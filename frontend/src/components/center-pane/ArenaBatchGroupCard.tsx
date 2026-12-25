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
      className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] transition hover:border-[var(--border-strong)]"
    >
      <div className="flex flex-col gap-2 px-4 py-3 md:flex-row md:items-center md:justify-between md:gap-4">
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
          <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-[var(--accent-soft)] text-[var(--accent-primary)]">
            {stats.isStreaming ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Layers className="h-3 w-3" />
            )}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-sans text-sm font-semibold text-[var(--text-primary)]">
                Batch Run
              </span>
              <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-secondary)]">
                {progressLabel}
              </span>
            </div>
            <p className="mt-0.5 truncate font-sans text-xs text-[var(--text-muted)]">
              {setup.modeLabel} · {setup.comparisonLabel}
              {setup.timestampLabel ? ` · ${setup.timestampLabel}` : ""}
            </p>
          </div>
        </button>

        <div className="flex flex-wrap items-center justify-end gap-1.5 text-[11px]">
          {stats.judged > 0 && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--bg-surface-elevated)] px-2.5 py-0.5 font-mono tabular-nums text-[var(--text-secondary)]">
              <span className="inline-flex items-center gap-1">
                <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[var(--side-a)]" />
                {stats.winsA}
              </span>
              <span className="text-[var(--text-muted)]">/</span>
              <span>Tie {stats.ties}</span>
              <span className="text-[var(--text-muted)]">/</span>
              <span className="inline-flex items-center gap-1">
                <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[var(--side-b)]" />
                {stats.winsB}
              </span>
            </span>
          )}
          {stats.errors > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[var(--status-danger-soft)] px-2 py-0.5 font-mono font-medium tabular-nums text-[var(--status-danger)]">
              <AlertTriangle className="h-3 w-3" />
              <span>{stats.errors} err</span>
            </span>
          )}
          {costLabel && (
            <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono tabular-nums text-[var(--text-secondary)]">
              {costLabel}
            </span>
          )}
        </div>
      </div>

      {expanded && (
        <div className="space-y-2.5 border-t border-[var(--border-subtle)] px-3 pb-3 pt-2.5 sm:px-4">
          {queryCount > 1 && (
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
                {stats.judged}/{queryCount} judged
              </span>
              <button
                type="button"
                onClick={onToggleAllChildren}
                className="cursor-pointer rounded-full bg-[var(--bg-surface-elevated)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                {allChildrenExpanded ? "Collapse all queries" : "Expand all queries"}
              </button>
            </div>
          )}
          <div className="space-y-2.5">{children}</div>
        </div>
      )}
    </section>
  );
}
