import type { ArenaSetupSummary, DividerReason } from "./arenaFeedGroups";

interface ArenaFeedDividerProps {
  setup: ArenaSetupSummary;
  reason: DividerReason;
}

export function ArenaFeedDivider({ setup, reason }: ArenaFeedDividerProps) {
  const firstDiff = setup.diffPills[0] ?? null;
  const extraDiffCount = Math.max(0, setup.diffPills.length - 1);
  const accentCls =
    reason === "setup_change"
      ? "border-cyan-500/30 bg-cyan-950/20 text-cyan-200/90"
      : "border-slate-800/90 bg-slate-900/70 text-slate-300";

  return (
    <div
      role="separator"
      aria-label={`${setup.modeLabel}: ${setup.comparisonLabel}`}
      className="flex items-center gap-2.5 py-1"
    >
      <span aria-hidden="true" className="h-px flex-1 bg-slate-800/80" />
      <div
        className={`flex max-w-full flex-wrap items-center justify-center gap-x-2 gap-y-0.5 rounded-full border px-3 py-1 text-[11px] ${accentCls}`}
      >
        <span className="font-semibold uppercase tracking-wide text-slate-400">
          {setup.modeLabel}
        </span>
        <span aria-hidden="true" className="text-slate-600">
          ·
        </span>
        <span className="min-w-0 max-w-[260px] truncate font-medium text-slate-200">
          {setup.comparisonLabel}
        </span>
        {firstDiff && (
          <span
            title={setup.diffPills.join(" · ")}
            className="hidden rounded border border-slate-700/70 bg-slate-950/70 px-1.5 py-0.2 font-mono text-[10px] text-slate-300 sm:inline-block"
          >
            {firstDiff}
            {extraDiffCount > 0 ? ` +${extraDiffCount}` : ""}
          </span>
        )}
        {setup.timestampLabel && (
          <>
            <span aria-hidden="true" className="text-slate-600">
              ·
            </span>
            <span className="shrink-0 font-mono text-[10px] text-slate-400">
              {setup.timestampLabel}
            </span>
          </>
        )}
      </div>
      <span aria-hidden="true" className="h-px flex-1 bg-slate-800/80" />
    </div>
  );
}
