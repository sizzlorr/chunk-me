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

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) {
        return;
      }
      if (document.querySelector('[role="dialog"][aria-modal="true"]')) {
        return;
      }
      onClose();
    }
    window.addEventListener("keydown", handleKeyDown, true);
    return () => window.removeEventListener("keydown", handleKeyDown, true);
  }, [onClose]);

  return (
    <div
      role="dialog"
      aria-label="Sequential Batch Evaluation Suite"
      className="max-h-full space-y-2.5 overflow-y-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-3.5 shadow-[var(--shadow-floating)]"
    >
      <input
        ref={fileInputRef}
        type="file"
        accept=".json,application/json"
        onChange={(event) => void handleFileImport(event)}
        className="hidden"
      />

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <ListChecks className="h-4 w-4 shrink-0 text-[var(--accent-primary)]" />
          <span className="text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
            Sequential Batch Evaluation Suite
          </span>
          <span className="whitespace-nowrap rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-secondary)]">
            {items.length}/{MAX_BATCH_QUERIES}
          </span>
          {factsAttachedCount > 0 && (
            <span className="whitespace-nowrap rounded-full bg-[var(--status-success-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--status-success)]">
              {factsAttachedCount} with expected_facts
            </span>
          )}
          {abstentionCount > 0 && (
            <span className="whitespace-nowrap rounded-full bg-[var(--status-warning-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--status-warning)]">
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
                className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-[var(--accent-soft)] px-2.5 py-1 font-medium text-[var(--accent-primary)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-50"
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
                className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <Upload className="h-3 w-3" />
                <span>Import .json</span>
              </button>
              {items.length > 0 && (
                <button
                  type="button"
                  onClick={() => setConfirmClearOpen(true)}
                  className="inline-flex cursor-pointer items-center gap-1 rounded-lg px-2 py-1 text-[var(--text-secondary)] transition hover:bg-[var(--status-danger-soft)] hover:text-[var(--status-danger)]"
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
            className="cursor-pointer rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            Close
          </button>
        </div>
      </div>

      {importError && (
        <div
          role="alert"
          className="rounded-lg border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-3 py-2 text-xs text-[var(--status-danger)]"
        >
          {importError}
        </div>
      )}

      {importNotice && (
        <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--accent-soft)] px-3 py-1.5 text-xs text-[var(--accent-primary)]">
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
