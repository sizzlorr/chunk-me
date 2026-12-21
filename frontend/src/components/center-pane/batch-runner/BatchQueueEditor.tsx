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
      <div className="flex items-center justify-between text-[11px] text-slate-400">
        <span>
          Paste one query per line (recommended 3–{MAX_BATCH_QUERIES}), load AI suggestions, or
          import a golden dataset <code className="text-slate-300">.json</code>.
        </span>
      </div>
      <textarea
        rows={4}
        value={draftText}
        onChange={(event) => onTextChange(event.target.value)}
        placeholder={
          "What formula and k parameter power hybrid retrieval?\nCompare Dense vs Hybrid RRF latency on multi-page sections.\nWhich Bluetooth 5.4 profiles are enabled by default? (abstention probe)"
        }
        className="w-full resize-y rounded-xl border border-slate-800 bg-slate-950 p-2.5 text-xs leading-relaxed text-slate-100 placeholder:text-slate-600 focus:border-indigo-500 focus:outline-none"
      />

      {items.length > 0 && (
        <div className="space-y-1 rounded-xl border border-slate-800/80 bg-slate-950/60 p-2">
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>Tag unanswerable queries as abstention probes (or append [abstention]):</span>
            <span className="font-mono text-[10px] text-slate-500">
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
                className={`inline-flex max-w-[260px] items-center gap-1 rounded-lg border px-2 py-0.5 text-[11px] transition ${
                  item.expectAbstention
                    ? "border-amber-500/45 bg-amber-500/15 text-amber-200"
                    : "border-slate-800 bg-slate-900/70 text-slate-400 hover:border-slate-700 hover:text-slate-200"
                }`}
              >
                <span className="font-mono text-[10px] opacity-75">#{idx + 1}</span>
                <span className="truncate">{item.query}</span>
                {item.expectAbstention && (
                  <span className="shrink-0 font-mono text-[9px] uppercase text-amber-300">
                    Abst
                  </span>
                )}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1.5">
            <Clock className="h-3.5 w-3.5 text-slate-400" />
            <span className="text-slate-400">Pacing:</span>
            <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5">
              {([0, 3, 6] as const).map((sec) => (
                <button
                  key={sec}
                  type="button"
                  onClick={() => onPacingChange(sec)}
                  className={`rounded-md px-2 py-0.5 font-mono text-[11px] transition ${
                    pacingSeconds === sec
                      ? "bg-indigo-500/20 font-semibold text-indigo-200"
                      : "text-slate-400 hover:text-slate-200"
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
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              runEval
                ? "border-indigo-500/45 bg-indigo-500/15 text-indigo-200"
                : "border-slate-800 bg-slate-950 text-slate-400 hover:border-slate-700 hover:text-slate-200"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                runEval ? "bg-indigo-400" : "bg-slate-600"
              }`}
            />
            <span>Run AI Judge: {runEval ? "On" : "Off"}</span>
          </button>
        </div>

        {completedRunCount > 0 && onOpenSaveReport && (
          <button
            type="button"
            onClick={onOpenSaveReport}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/45 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/25"
          >
            <BarChart3 className="h-3.5 w-3.5" />
            <span>Save / Publish Report</span>
          </button>
        )}

        <button
          type="button"
          disabled={items.length === 0 || !isConfigValid || !hasReadyIndex}
          onClick={onRequestStart}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-indigo-400 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
        >
          <Play className="h-3.5 w-3.5 fill-current" />
          <span>Run Batch ({items.length})</span>
        </button>
      </div>
    </div>
  );
}
