import type { ArenaSetupSummary, DividerReason } from "./arenaFeedGroups";

interface ArenaFeedDividerProps {
  setup: ArenaSetupSummary;
  reason: DividerReason;
}

export function ArenaFeedDivider({ setup, reason }: ArenaFeedDividerProps) {
  const firstDiff = setup.diffPills[0] ?? null;
  const extraDiffCount = Math.max(0, setup.diffPills.length - 1);
  const isSetupChange = reason === "setup_change";

  return (
    <div
      role="separator"
      aria-label={`${setup.modeLabel}: ${setup.comparisonLabel}`}
      className="flex items-center gap-3 py-2"
    >
      <span aria-hidden="true" className="h-px flex-1 bg-[var(--border-subtle)]" />
      <div className="flex max-w-full flex-wrap items-center justify-center gap-x-1.5 gap-y-0.5 bg-transparent px-1 font-sans text-[11px] text-[var(--text-muted)]">
        {isSetupChange && (
          <span
            aria-hidden="true"
            className="h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--accent-primary)]"
          />
        )}
        <span className="font-medium text-[var(--text-muted)]">{setup.modeLabel}</span>
        <span aria-hidden="true">·</span>
        <span
          className={`min-w-0 max-w-[260px] truncate ${
            isSetupChange ? "font-medium text-[var(--text-secondary)]" : "text-[var(--text-muted)]"
          }`}
        >
          {setup.comparisonLabel}
        </span>
        {firstDiff && (
          <>
            <span aria-hidden="true">·</span>
            <span
              title={setup.diffPills.join(" · ")}
              className="hidden font-medium text-[var(--accent-primary)] sm:inline"
            >
              {firstDiff}
              {extraDiffCount > 0 ? ` +${extraDiffCount}` : ""}
            </span>
          </>
        )}
        {setup.timestampLabel && (
          <>
            <span aria-hidden="true">·</span>
            <span className="shrink-0">{setup.timestampLabel}</span>
          </>
        )}
      </div>
      <span aria-hidden="true" className="h-px flex-1 bg-[var(--border-subtle)]" />
    </div>
  );
}
