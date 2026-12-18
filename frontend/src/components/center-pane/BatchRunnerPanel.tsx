import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Clock,
  ListChecks,
  Loader2,
  Pause,
  Play,
  SkipForward,
  Sparkles,
  Square,
  Trash2,
  Upload,
} from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import type { ArenaRunRead } from "../../api/types";
import { ConfirmModal } from "../ui/ConfirmModal";

export const MAX_BATCH_QUERIES = 10;

export type BatchRunnerStatus = "idle" | "running" | "paused" | "completed";
export type BatchItemStatus = "pending" | "running" | "done" | "skipped" | "paused";
export type BatchPacingSeconds = 0 | 3 | 6;

export interface BatchQueueItem {
  id: string;
  query: string;
  expectedFacts: string[];
  expectAbstention?: boolean;
  status: BatchItemStatus;
  run?: ArenaRunRead;
  error?: string;
}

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

function makeBatchItem(
  query: string,
  expectedFacts: string[] = [],
  expectAbstention = false
): BatchQueueItem {
  return {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    query: query.trim(),
    expectedFacts,
    expectAbstention,
    status: "pending",
  };
}

function normalizeFacts(raw: unknown): string[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw
    .map((entry) => (typeof entry === "string" ? entry.trim() : ""))
    .filter((entry) => entry.length > 0);
}

interface RawJsonCase {
  query: string;
  filename?: string;
  expectedFacts: string[];
  expectAbstention: boolean;
}

function extractRawCases(parsed: unknown): RawJsonCase[] {
  const entries = Array.isArray(parsed) ? parsed : parsed && typeof parsed === "object" ? [parsed] : [];
  const extracted: RawJsonCase[] = [];

  for (const entry of entries) {
    if (typeof entry === "string") {
      const q = entry.trim();
      if (q) {
        extracted.push({ query: q, expectedFacts: [], expectAbstention: false });
      }
      continue;
    }
    if (entry && typeof entry === "object") {
      const record = entry as Record<string, unknown>;
      const rawQuery = typeof record.query === "string" ? record.query.trim() : "";
      if (!rawQuery) {
        continue;
      }
      const rawFilename = typeof record.filename === "string" ? record.filename.trim() : undefined;
      extracted.push({
        query: rawQuery,
        filename: rawFilename,
        expectedFacts: normalizeFacts(record.expected_facts),
        expectAbstention:
          record.expect_abstention === true || record.category === "abstention_probe",
      });
    }
  }
  return extracted;
}

export function parseBatchJsonImport(
  rawText: string,
  activeFilename: string
): { items: BatchQueueItem[]; notice: string | null } {
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawText);
  } catch {
    throw new Error("Invalid JSON file. Expected an array of eval cases or a single exported case.");
  }

  const allCases = extractRawCases(parsed);
  if (allCases.length === 0) {
    throw new Error("No valid query items found in the imported JSON.");
  }

  const activeLower = activeFilename.trim().toLowerCase();
  const hasFilenameTags = allCases.some((c) => Boolean(c.filename));
  let filtered = allCases;
  let notice: string | null = null;

  if (hasFilenameTags && activeLower) {
    const matching = allCases.filter((c) => (c.filename ?? "").toLowerCase() === activeLower);
    if (matching.length > 0) {
      filtered = matching;
      const skippedCount = allCases.length - matching.length;
      if (skippedCount > 0) {
        notice = `Loaded ${Math.min(matching.length, MAX_BATCH_QUERIES)} case(s) for ${activeFilename} (skipped ${skippedCount} from other documents).`;
      }
    } else {
      notice = `No cases matched "${activeFilename}" — loaded ${Math.min(allCases.length, MAX_BATCH_QUERIES)} query(ies) anyway.`;
    }
  }

  const truncated = filtered.length > MAX_BATCH_QUERIES;
  const capped = filtered.slice(0, MAX_BATCH_QUERIES);
  if (truncated) {
    notice = `${notice ? `${notice} ` : ""}Capped at ${MAX_BATCH_QUERIES} queries per batch.`;
  }

  return {
    items: capped.map((c) => makeBatchItem(c.query, c.expectedFacts, c.expectAbstention)),
    notice,
  };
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
  const progressPct =
    items.length > 0 ? Math.round((completedCount / items.length) * 100) : 0;

  function handleTextChange(raw: string) {
    setImportError(null);
    setDraftText(raw);

    const parsedLines = raw
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .slice(0, MAX_BATCH_QUERIES)
      .map((line) => {
        const match = line.match(/^(.*?)\s*\[abstention\]\s*$/i);
        if (match && match[1].trim()) {
          return { query: match[1].trim(), taggedAbstention: true };
        }
        return { query: line, taggedAbstention: false };
      });

    const nextKey = parsedLines.map((entry) => entry.query).join("\n");
    lastParsedKeyRef.current = nextKey;
    if (nextKey === externalItemsKey) {
      return;
    }

    const existingFactsByQuery = new Map<string, string[]>();
    const existingAbstentionByQuery = new Map<string, boolean>();
    for (const prev of items) {
      const key = prev.query.toLowerCase();
      if (prev.expectedFacts.length > 0) {
        existingFactsByQuery.set(key, prev.expectedFacts);
      }
      if (prev.expectAbstention) {
        existingAbstentionByQuery.set(key, true);
      }
    }

    onReplaceItems(
      parsedLines.map(({ query, taggedAbstention }) => {
        const key = query.toLowerCase();
        return makeBatchItem(
          query,
          existingFactsByQuery.get(key) ?? [],
          taggedAbstention || (existingAbstentionByQuery.get(key) ?? false)
        );
      })
    );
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
            onChange={(event) => handleTextChange(event.target.value)}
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
                    onClick={() => handleToggleAbstention(item.id)}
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
              onClick={() => setConfirmStartOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-indigo-400 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              <span>Run Batch ({items.length})</span>
            </button>
          </div>
        </div>
      ) : (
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
                  {pauseReason} Wait a moment and click <strong>Resume</strong> to retry this
                  query, or <strong>Skip</strong> to continue.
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
                <span className="w-5 shrink-0 font-mono text-[11px] text-slate-500">
                  #{idx + 1}
                </span>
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
