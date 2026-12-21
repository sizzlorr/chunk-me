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
            <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400" />
          ) : (
            <Pause className="h-3.5 w-3.5 text-amber-400" />
          )}
          <span className="font-semibold text-slate-100">
            Query {Math.min(currentIndex + 1, items.length)} / {items.length}
          </span>
          {countdownSeconds !== null && countdownSeconds > 0 && (
            <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] text-cyan-200">
              Next query in {countdownSeconds}s…
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {batchStatus === "running" ? (
            <button
              type="button"
              onClick={onPauseBatch}
              className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 font-medium text-amber-200 transition hover:bg-amber-500/25"
            >
              <Pause className="h-3 w-3" />
              <span>Pause</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={onResumeBatch}
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1 font-medium text-emerald-200 transition hover:bg-emerald-500/25"
            >
              <Play className="h-3 w-3 fill-current" />
              <span>Resume</span>
            </button>
          )}
          <button
            type="button"
            onClick={onSkipCurrent}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 font-medium text-slate-200 transition hover:border-slate-600"
          >
            <SkipForward className="h-3 w-3" />
            <span>Skip</span>
          </button>
          <button
            type="button"
            onClick={onStopBatch}
            className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 font-medium text-rose-200 transition hover:bg-rose-500/25"
          >
            <Square className="h-3 w-3 fill-current" />
            <span>Stop</span>
          </button>
        </div>
      </div>

      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
        <div
          className="h-full bg-indigo-400 transition-all duration-300"
          style={{ width: `${progressPct}%` }}
        />
      </div>

      {pauseReason && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-950/35 px-3 py-2 text-xs text-amber-200"
        >
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
          <div className="space-y-0.5">
            <div className="font-semibold">Batch auto-paused</div>
            <p className="text-amber-100/90">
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
                ? "border-cyan-500/40 bg-cyan-950/25 text-cyan-100"
                : item.status === "paused"
                  ? "border-amber-500/40 bg-amber-950/25 text-amber-100"
                  : "border-slate-800/80 bg-slate-950/60 text-slate-300"
            }`}
          >
            <span className="w-5 shrink-0 font-mono text-[11px] text-slate-500">#{idx + 1}</span>
            {item.status === "done" && (
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
            )}
            {item.status === "running" && (
              <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-cyan-400" />
            )}
            {item.status === "paused" && (
              <Pause className="h-3.5 w-3.5 shrink-0 text-amber-400" />
            )}
            {item.status === "skipped" && (
              <SkipForward className="h-3.5 w-3.5 shrink-0 text-slate-500" />
            )}
            {item.status === "pending" && (
              <span className="h-2 w-2 shrink-0 rounded-full bg-slate-700" />
            )}
            <span className="min-w-0 flex-1 truncate">{item.query}</span>
            {item.expectAbstention && (
              <span className="shrink-0 rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                Abstention
              </span>
            )}
            <span className="shrink-0 font-mono text-[10px] uppercase text-slate-500">
              {item.status}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
