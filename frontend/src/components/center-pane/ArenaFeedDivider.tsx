import type { ArenaSetupSummary, DividerReason } from "./arenaFeedGroups";

interface ArenaFeedDividerProps {
  setup: ArenaSetupSummary;
  reason: DividerReason;
}

export function ArenaFeedDivider({ setup, reason }: ArenaFeedDividerProps) {
  const firstDiff = setup.diffPills[0] ?? null;
  const extraDiffCount = Math.max(0, setup.diffPills.length - 1);
  const pillCls =
    reason === "setup_change"
      ? "border-[var(--border-strong)] bg-[var(--accent-soft)] text-[var(--text-primary)]"
      : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]";

  return (
    <div
      role="separator"
      aria-label={`${setup.modeLabel}: ${setup.comparisonLabel}`}
      className="flex items-center gap-2.5 py-1"
    >
      <span aria-hidden="true" className="h-px flex-1 bg-[var(--border-subtle)]" />
      <div
        className={`flex max-w-full flex-wrap items-center justify-center gap-x-2 gap-y-0.5 rounded-full border px-3 py-1 font-sans text-[11px] ${pillCls}`}
      >
        <span className="font-semibold text-[var(--text-muted)]">{setup.modeLabel}</span>
        <span aria-hidden="true" className="text-[var(--text-muted)]">
          ·
        </span>
        <span className="min-w-0 max-w-[260px] truncate font-medium text-[var(--text-primary)]">
          {setup.comparisonLabel}
        </span>
        {firstDiff && (
          <span
            title={setup.diffPills.join(" · ")}
            className="hidden rounded-full bg-[var(--bg-pane)] px-1.5 py-0.5 font-sans text-[10px] leading-none text-[var(--text-secondary)] sm:inline-block"
          >
            {firstDiff}
            {extraDiffCount > 0 ? ` +${extraDiffCount}` : ""}
          </span>
        )}
        {setup.timestampLabel && (
          <>
            <span aria-hidden="true" className="text-[var(--text-muted)]">
              ·
            </span>
            <span className="shrink-0 font-sans text-[11px] text-[var(--text-muted)]">
              {setup.timestampLabel}
            </span>
          </>
        )}
      </div>
      <span aria-hidden="true" className="h-px flex-1 bg-[var(--border-subtle)]" />
    </div>
  );
}
