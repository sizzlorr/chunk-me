import { ListChecks, Loader2, Sparkles, Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { ConfirmModal } from "../ui/ConfirmModal";
import { BatchExecutionProgress } from "./batch-runner/BatchExecutionProgress";
import { BatchQueueEditor } from "./batch-runner/BatchQueueEditor";
import {
  MAX_BATCH_QUERIES,
  parseBatchJsonImport,
  parseBatchLines,
  type BatchItemStatus,
  type BatchPacingSeconds,
  type BatchQueueItem,
  type BatchRunnerStatus,
} from "./batch-runner/batchImport";

export { MAX_BATCH_QUERIES, parseBatchJsonImport };
export type { BatchItemStatus, BatchPacingSeconds, BatchQueueItem, BatchRunnerStatus };

interface BatchRunnerPanelProps {
  documentFilename: string;
  items: BatchQueueItem[];
  batchStatus: BatchRunnerStatus;
  currentIndex: number;
  pacingSeconds: BatchPacingSeconds;
  countdownSeconds: number | null;
  runEval: boolean;
  pauseReason: string | null;
  isConfigValid: boolean;
  hasReadyIndex: boolean;
  suggestLoading: boolean;
  onReplaceItems: (nextItems: BatchQueueItem[]) => void;
  onPacingChange: (seconds: BatchPacingSeconds) => void;
  onRunEvalChange: (next: boolean) => void;
  onUseSuggestions: () => void;
  onStartBatch: () => void;
  onPauseBatch: () => void;
  onResumeBatch: () => void;
  onSkipCurrent: () => void;
  onStopBatch: () => void;
  onOpenSaveReport?: () => void;
  onClose: () => void;
}

export function BatchRunnerPanel({
  documentFilename,
  items,
  batchStatus,
  currentIndex,
  pacingSeconds,
  countdownSeconds,
  runEval,
  pauseReason,
  isConfigValid,
  hasReadyIndex,
  suggestLoading,
  onReplaceItems,
  onPacingChange,
  onRunEvalChange,
  onUseSuggestions,
  onStartBatch,
  onPauseBatch,
  onResumeBatch,
  onSkipCurrent,
  onStopBatch,
  onOpenSaveReport,
  onClose,
}: BatchRunnerPanelProps) {
  const [importNotice, setImportNotice] = useState<string | null>(null);
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);
  const [confirmStartOpen, setConfirmStartOpen] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const isActive = batchStatus === "running" || batchStatus === "paused";
  const externalItemsKey = items.map((item) => item.query).join("\n");
  const [draftText, setDraftText] = useState<string>(externalItemsKey);
  const lastParsedKeyRef = useRef<string>(externalItemsKey);

  useEffect(() => {
    if (externalItemsKey !== lastParsedKeyRef.current) {
      lastParsedKeyRef.current = externalItemsKey;
      setDraftText(externalItemsKey);
    }
  }, [externalItemsKey]);

  const factsAttachedCount = items.filter((item) => item.expectedFacts.length > 0).length;
  const abstentionCount = items.filter((item) => Boolean(item.expectAbstention)).length;
  const completedRunCount = items.filter(
    (item) => item.status === "done" && item.run !== undefined
  ).length;
  const completedCount = items.filter(
    (item) => item.status === "done" || item.status === "skipped"
  ).length;
  const progressPct = items.length > 0 ? Math.round((completedCount / items.length) * 100) : 0;

  function handleTextChange(raw: string) {
    setImportError(null);
    setDraftText(raw);
    const { nextKey, items: nextItems } = parseBatchLines(raw, items);
    lastParsedKeyRef.current = nextKey;
    if (nextKey === externalItemsKey) {
      return;
    }
    onReplaceItems(nextItems);
  }

  function handleToggleAbstention(itemId: string) {
    onReplaceItems(
      items.map((item) =>
        item.id === itemId ? { ...item, expectAbstention: !item.expectAbstention } : item
      )
    );
  }

  async function handleFileImport(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) {
      return;
    }
    setImportError(null);
    setImportNotice(null);
    try {
      const content = await file.text();
      const result = parseBatchJsonImport(content, documentFilename);
      onReplaceItems(result.items);
      setImportNotice(result.notice);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : "Failed to import JSON.");
    }
  }

  return (
    <div className="max-h-full space-y-2.5 overflow-y-auto rounded-xl border border-indigo-500/35 bg-slate-900/95 p-3 shadow-xl">
      <input
        ref={fileInputRef}
        type="file"
        accept=".json,application/json"
        onChange={(event) => void handleFileImport(event)}
        className="hidden"
      />

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <ListChecks className="h-4 w-4 shrink-0 text-indigo-400" />
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Sequential Batch Evaluation Suite
          </span>
          <span className="whitespace-nowrap rounded-full border border-indigo-500/35 bg-indigo-500/15 px-2 py-0.5 font-mono text-[11px] font-medium text-indigo-200">
            {items.length}/{MAX_BATCH_QUERIES}
          </span>
          {factsAttachedCount > 0 && (
            <span className="whitespace-nowrap rounded-full border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-200">
              {factsAttachedCount} with expected_facts
            </span>
          )}
          {abstentionCount > 0 && (
            <span className="whitespace-nowrap rounded-full border border-amber-500/35 bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-200">
              {abstentionCount} abstention
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {!isActive && (
            <>
              <button
                type="button"
                disabled={suggestLoading}
                onClick={onUseSuggestions}
                className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 font-medium text-cyan-200 transition hover:bg-cyan-500/20 disabled:opacity-50"
              >
                {suggestLoading ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <Sparkles className="h-3 w-3" />
                )}
                <span>Use Suggestions</span>
              </button>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 font-medium text-slate-200 transition hover:border-indigo-500/45 hover:text-indigo-200"
              >
                <Upload className="h-3 w-3" />
                <span>Import .json</span>
              </button>
              {items.length > 0 && (
                <button
                  type="button"
                  onClick={() => setConfirmClearOpen(true)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-800 px-2 py-1 text-slate-400 transition hover:border-rose-500/40 hover:text-rose-200"
                >
                  <Trash2 className="h-3 w-3" />
                  <span>Clear</span>
                </button>
              )}
            </>
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-800 px-2.5 py-1 text-slate-400 transition hover:border-slate-700 hover:text-white"
          >
            Close
          </button>
        </div>
      </div>

      {importError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-2 text-xs text-rose-200"
        >
          {importError}
        </div>
      )}

      {importNotice && (
        <div className="rounded-lg border border-cyan-500/30 bg-cyan-950/25 px-3 py-1.5 text-xs text-cyan-200">
          {importNotice}
        </div>
      )}

      {!isActive ? (
        <BatchQueueEditor
          items={items}
          draftText={draftText}
          abstentionCount={abstentionCount}
          completedRunCount={completedRunCount}
          pacingSeconds={pacingSeconds}
          runEval={runEval}
          isConfigValid={isConfigValid}
          hasReadyIndex={hasReadyIndex}
          onTextChange={handleTextChange}
          onToggleAbstention={handleToggleAbstention}
          onPacingChange={onPacingChange}
          onRunEvalChange={onRunEvalChange}
          onOpenSaveReport={onOpenSaveReport}
          onRequestStart={() => setConfirmStartOpen(true)}
        />
      ) : (
        <BatchExecutionProgress
          items={items}
          batchStatus={batchStatus}
          currentIndex={currentIndex}
          countdownSeconds={countdownSeconds}
          progressPct={progressPct}
          pauseReason={pauseReason}
          onPauseBatch={onPauseBatch}
          onResumeBatch={onResumeBatch}
          onSkipCurrent={onSkipCurrent}
          onStopBatch={onStopBatch}
        />
      )}

      <ConfirmModal
        open={confirmClearOpen}
        title="Clear batch queue?"
        description={`Remove all ${items.length} ${items.length === 1 ? "query" : "queries"} from the current batch queue?`}
        confirmLabel="Clear Queue"
        onCancel={() => setConfirmClearOpen(false)}
        onConfirm={() => {
          setImportNotice(null);
          setImportError(null);
          lastParsedKeyRef.current = "";
          setDraftText("");
          onReplaceItems([]);
          setConfirmClearOpen(false);
        }}
      />

      <ConfirmModal
        open={confirmStartOpen}
        tone="primary"
        title="Start batch evaluation?"
        description={`This will sequentially execute ${items.length} ${
          items.length === 1 ? "query" : "queries"
        } (${items.length * 2} Arena side generations${
          runEval ? " + live AI Judge evaluations" : ", latency-only without AI Judge"
        }) with ${pacingSeconds}s pacing.`}
        detail={`${documentFilename} · ${items.length} ${
          items.length === 1 ? "query" : "queries"
        } · ${pacingSeconds}s pacing · AI Judge: ${runEval ? "On" : "Off"}`}
        confirmLabel={`Run Batch (${items.length})`}
        onCancel={() => setConfirmStartOpen(false)}
        onConfirm={() => {
          setConfirmStartOpen(false);
          onStartBatch();
        }}
      />
    </div>
  );
}
