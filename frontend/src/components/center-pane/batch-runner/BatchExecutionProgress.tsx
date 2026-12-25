import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Pause,
  Play,
  SkipForward,
  Square,
} from "lucide-react";
import type { BatchQueueItem, BatchRunnerStatus } from "./batchImport";

interface BatchExecutionProgressProps {
  items: BatchQueueItem[];
  batchStatus: BatchRunnerStatus;
  currentIndex: number;
  countdownSeconds: number | null;
  progressPct: number;
  pauseReason: string | null;
  onPauseBatch: () => void;
  onResumeBatch: () => void;
  onSkipCurrent: () => void;
  onStopBatch: () => void;
}

export function BatchExecutionProgress({
  items,
  batchStatus,
  currentIndex,
  countdownSeconds,
  progressPct,
  pauseReason,
  onPauseBatch,
  onResumeBatch,
  onSkipCurrent,
  onStopBatch,
}: BatchExecutionProgressProps) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2">
          {batchStatus === "running" ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--accent-primary)]" />
          ) : (
            <Pause className="h-3.5 w-3.5 text-[var(--status-warning)]" />
          )}
          <span className="font-semibold text-[var(--text-primary)]">
            Query{" "}
            <span className="font-mono tabular-nums">
              {Math.min(currentIndex + 1, items.length)} / {items.length}
            </span>
          </span>
          {countdownSeconds !== null && countdownSeconds > 0 && (
            <span className="rounded-full bg-[var(--accent-soft)] px-2 py-0.5 font-mono text-[11px] tabular-nums text-[var(--accent-primary)]">
              Next query in {countdownSeconds}s…
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {batchStatus === "running" ? (
            <button
              type="button"
              onClick={onPauseBatch}
              className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-[var(--status-warning-soft)] px-2.5 py-1 font-medium text-[var(--status-warning)] transition hover:opacity-85"
            >
              <Pause className="h-3 w-3" />
              <span>Pause</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={onResumeBatch}
              className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-[var(--status-success-soft)] px-2.5 py-1 font-medium text-[var(--status-success)] transition hover:opacity-85"
            >
              <Play className="h-3 w-3 fill-current" />
              <span>Resume</span>
            </button>
          )}
          <button
            type="button"
            onClick={onSkipCurrent}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <SkipForward className="h-3 w-3" />
            <span>Skip</span>
          </button>
          <button
            type="button"
            onClick={onStopBatch}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-[var(--status-danger-soft)] px-2.5 py-1 font-medium text-[var(--status-danger)] transition hover:opacity-85"
          >
            <Square className="h-3 w-3 fill-current" />
            <span>Stop</span>
          </button>
        </div>
      </div>

      <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-surface-elevated)]">
        <div
          className="h-full bg-[var(--accent-primary)] transition-all duration-300"
          style={{ width: `${progressPct}%` }}
        />
      </div>

      {pauseReason && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--status-warning-soft)] px-3 py-2 text-xs text-[var(--status-warning)]"
        >
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <div className="space-y-0.5">
            <div className="font-semibold">Batch auto-paused</div>
            <p className="text-[var(--text-primary)]">
              {pauseReason} Wait a moment and click <strong>Resume</strong> to retry this query,
              or <strong>Skip</strong> to continue.
            </p>
          </div>
        </div>
      )}

      <ul className="max-h-36 space-y-1 overflow-y-auto pr-1 text-xs">
        {items.map((item, idx) => (
          <li
            key={item.id}
            className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 ${
              item.status === "running"
                ? "border-[var(--border-strong)] bg-[var(--accent-soft)] text-[var(--text-primary)]"
                : item.status === "paused"
                  ? "border-[var(--border-subtle)] bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]"
            }`}
          >
            <span className="w-5 shrink-0 font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
              #{idx + 1}
            </span>
            {item.status === "done" && (
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[var(--status-success)]" />
            )}
            {item.status === "running" && (
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[var(--accent-primary)]" />
            )}
            {item.status === "paused" && (
              <Pause className="h-3.5 w-3.5 shrink-0 text-[var(--status-warning)]" />
            )}
            {item.status === "skipped" && (
              <SkipForward className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
            )}
            {item.status === "pending" && (
              <span className="h-2 w-2 shrink-0 rounded-full bg-[var(--border-strong)]" />
            )}
            <span className="min-w-0 flex-1 truncate">{item.query}</span>
            {item.expectAbstention && (
              <span className="shrink-0 rounded-full bg-[var(--status-warning-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--status-warning)]">
                Abstention
              </span>
            )}
            <span className="shrink-0 font-sans text-[10px] font-medium uppercase text-[var(--text-muted)]">
              {item.status}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
