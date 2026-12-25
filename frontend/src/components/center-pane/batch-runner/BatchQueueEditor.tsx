import { BarChart3, Clock, Play } from "lucide-react";
import { MAX_BATCH_QUERIES, type BatchPacingSeconds, type BatchQueueItem } from "./batchImport";

interface BatchQueueEditorProps {
  items: BatchQueueItem[];
  draftText: string;
  abstentionCount: number;
  completedRunCount: number;
  pacingSeconds: BatchPacingSeconds;
  runEval: boolean;
  isConfigValid: boolean;
  hasReadyIndex: boolean;
  onTextChange: (raw: string) => void;
  onToggleAbstention: (itemId: string) => void;
  onPacingChange: (seconds: BatchPacingSeconds) => void;
  onRunEvalChange: (next: boolean) => void;
  onOpenSaveReport?: () => void;
  onRequestStart: () => void;
}

export function BatchQueueEditor({
  items,
  draftText,
  abstentionCount,
  completedRunCount,
  pacingSeconds,
  runEval,
  isConfigValid,
  hasReadyIndex,
  onTextChange,
  onToggleAbstention,
  onPacingChange,
  onRunEvalChange,
  onOpenSaveReport,
  onRequestStart,
}: BatchQueueEditorProps) {
  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
        <span>
          Paste one query per line (recommended 3–{MAX_BATCH_QUERIES}), load AI suggestions, or
          import a golden dataset{" "}
          <code className="rounded bg-[var(--bg-surface-elevated)] px-1 py-0.5 text-[var(--text-primary)]">
            .json
          </code>
          .
        </span>
      </div>
      <textarea
        rows={4}
        value={draftText}
        onChange={(event) => onTextChange(event.target.value)}
        placeholder={
          "What formula and k parameter power hybrid retrieval?\nCompare Dense vs Hybrid RRF latency on multi-page sections.\nWhich Bluetooth 5.4 profiles are enabled by default? (abstention probe)"
        }
        className="w-full resize-y rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 text-xs leading-relaxed text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--border-strong)] focus:outline-none"
      />

      {items.length > 0 && (
        <div className="space-y-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
          <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
            <span>Tag unanswerable queries as abstention probes (or append [abstention]):</span>
            <span className="font-mono text-[10px] tabular-nums text-[var(--text-muted)]">
              {items.length - abstentionCount} answerable · {abstentionCount} abstention
            </span>
          </div>
          <div className="flex max-h-24 flex-wrap gap-1.5 overflow-y-auto pt-0.5">
            {items.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                aria-pressed={Boolean(item.expectAbstention)}
                onClick={() => onToggleAbstention(item.id)}
                title={item.query}
                className={`inline-flex max-w-[260px] cursor-pointer items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] transition ${
                  item.expectAbstention
                    ? "border-[var(--border-subtle)] bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-pane)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                }`}
              >
                <span className="font-mono text-[10px] tabular-nums opacity-75">#{idx + 1}</span>
                <span className="truncate">{item.query}</span>
                {item.expectAbstention && (
                  <span className="shrink-0 text-[9px] font-semibold uppercase">Abst</span>
                )}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1.5">
            <Clock className="h-3.5 w-3.5 text-[var(--text-muted)]" />
            <span className="text-[var(--text-secondary)]">Pacing:</span>
            <div className="inline-flex rounded-lg bg-[var(--bg-surface-elevated)] p-0.5">
              {([0, 3, 6] as const).map((sec) => (
                <button
                  key={sec}
                  type="button"
                  onClick={() => onPacingChange(sec)}
                  className={`cursor-pointer rounded-md px-2 py-0.5 font-mono text-[11px] tabular-nums transition ${
                    pacingSeconds === sec
                      ? "bg-[var(--bg-pane)] font-semibold text-[var(--text-primary)] shadow-sm"
                      : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  {sec}s
                </button>
              ))}
            </div>
          </div>

          <button
            type="button"
            role="switch"
            aria-checked={runEval}
            onClick={() => onRunEvalChange(!runEval)}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              runEval
                ? "border-[var(--border-strong)] bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                runEval ? "bg-[var(--accent-primary)]" : "bg-[var(--text-muted)]"
              }`}
            />
            <span>Run AI Judge: {runEval ? "On" : "Off"}</span>
          </button>
        </div>

        <div className="flex items-center gap-2">
          {completedRunCount > 0 && onOpenSaveReport && (
            <button
              type="button"
              onClick={onOpenSaveReport}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-[var(--accent-soft)] px-3 py-1.5 text-xs font-semibold text-[var(--accent-primary)] transition hover:opacity-85"
            >
              <BarChart3 className="h-3.5 w-3.5" />
              <span>Save / Publish Report</span>
            </button>
          )}

          <button
            type="button"
            disabled={items.length === 0 || !isConfigValid || !hasReadyIndex}
            onClick={onRequestStart}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-[var(--accent-primary)] px-3.5 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:cursor-not-allowed disabled:bg-[var(--bg-hover)] disabled:text-[var(--text-muted)]"
          >
            <Play className="h-3.5 w-3.5 fill-current" />
            <span>Run Batch ({items.length})</span>
          </button>
        </div>
      </div>
    </div>
  );
}
