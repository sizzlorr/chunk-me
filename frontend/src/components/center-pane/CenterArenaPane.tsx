import { Columns2, Loader2, Send, Square } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ActiveCitationPreview,
  ArenaMode,
  ArenaRunRead,
  ArenaSide,
  DocumentSummary,
  ModelCatalogItem,
} from "../../api/types";
import { ArenaControls } from "./ArenaControls";
import { ArenaRunCard } from "./ArenaRunCard";
import { useArenaStream } from "./useArenaStream";

interface CenterArenaPaneProps {
  selectedDocument: DocumentSummary | null;
  onSelectCitation?: (preview: ActiveCitationPreview) => void;
}

export function CenterArenaPane({ selectedDocument, onSelectCitation }: CenterArenaPaneProps) {
  const [models, setModels] = useState<ModelCatalogItem[]>([]);
  const [runs, setRuns] = useState<ArenaRunRead[]>([]);
  const [loadingRuns, setLoadingRuns] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const [mode, setMode] = useState<ArenaMode>("model_comparison");
  const [indexAId, setIndexAId] = useState("");
  const [indexBId, setIndexBId] = useState("");
  const [modelA, setModelA] = useState("");
  const [modelB, setModelB] = useState("");
  const [topK, setTopK] = useState(5);
  const [useReranker, setUseReranker] = useState(true);
  const [query, setQuery] = useState("");

  const feedBottomRef = useRef<HTMLDivElement | null>(null);
  const {
    streaming,
    retryingTarget,
    activeRun,
    streamError,
    startStream,
    retrySide,
    abortStream,
    clearActiveRun,
  } = useArenaStream();

  const readyIndexes = useMemo(
    () => (selectedDocument?.indexes ?? []).filter((idx) => idx.status === "ready"),
    [selectedDocument]
  );

  // Load curated model catalog once on mount.
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const catalog = await apiClient.listModels();
        if (cancelled) {
          return;
        }
        setModels(catalog);
        const available = catalog.filter((m) => m.available);
        const first = available[0] ?? catalog[0];
        const second = available[1] ?? available[0] ?? catalog[1] ?? catalog[0];
        if (first) {
          setModelA((prev) => prev || first.id);
        }
        if (second) {
          setModelB((prev) => prev || second.id);
        }
      } catch {
        // non-fatal; surfaced when user tries to run
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Sync default index selections when selected document or its ready indexes change.
  useEffect(() => {
    if (readyIndexes.length === 0) {
      setIndexAId("");
      setIndexBId("");
      return;
    }
    setIndexAId((prev) =>
      readyIndexes.some((idx) => idx.id === prev) ? prev : readyIndexes[0].id
    );
    setIndexBId((prev) => {
      if (readyIndexes.length < 2) {
        return "";
      }
      if (readyIndexes.some((idx) => idx.id === prev)) {
        return prev;
      }
      return readyIndexes[1].id;
    });
    if (readyIndexes.length < 2 && mode === "strategy_comparison") {
      setMode("model_comparison");
    }
  }, [mode, readyIndexes]);

  // Load persisted single-turn Arena history when the active document changes.
  const loadHistory = useCallback(async (documentId: string) => {
    setLoadingRuns(true);
    setHistoryError(null);
    try {
      const history = await apiClient.listArenaRuns(documentId);
      // Display oldest -> newest so the active trial appends naturally at the bottom.
      setRuns([...history].reverse());
    } catch (err) {
      setHistoryError(err instanceof ApiError ? err.detail : "Failed to load Arena history.");
    } finally {
      setLoadingRuns(false);
    }
  }, []);

  useEffect(() => {
    clearActiveRun();
    if (!selectedDocument) {
      setRuns([]);
      return;
    }
    void loadHistory(selectedDocument.id);
  }, [clearActiveRun, loadHistory, selectedDocument]);

  useEffect(() => {
    if (streaming || activeRun) {
      feedBottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [activeRun, streaming]);

  async function submitQuery() {
    if (!selectedDocument || streaming) {
      return;
    }
    const trimmed = query.trim();
    if (!trimmed || !indexAId || !modelA) {
      return;
    }
    if (mode === "strategy_comparison" && (!indexBId || indexBId === indexAId)) {
      return;
    }
    if (mode === "model_comparison" && !modelB) {
      return;
    }

    setQuery("");
    await startStream(
      {
        document_id: selectedDocument.id,
        mode,
        query: trimmed,
        index_a_id: indexAId,
        index_b_id: mode === "strategy_comparison" ? indexBId : null,
        model_a: modelA,
        model_b: mode === "model_comparison" ? modelB : modelA,
        top_k: topK,
        use_reranker: useReranker,
      },
      {
        onComplete: (completedRun) => {
          setRuns((prev) => [...prev, completedRun]);
          clearActiveRun();
        },
      }
    );
  }

  function handleRetrySide(runId: string, side: ArenaSide) {
    if (streaming) {
      return;
    }

    setRuns((prev) =>
      prev.map((run) => {
        if (run.id !== runId) {
          return run;
        }
        if (side === "a") {
          return {
            ...run,
            response_a: "",
            metrics_a: {
              ...run.metrics_a,
              ttft_ms: null,
              total_ms: 0,
              input_tokens: 0,
              output_tokens: 0,
              cost_usd: 0,
              error: null,
            },
          };
        }
        return {
          ...run,
          response_b: "",
          metrics_b: {
            ...run.metrics_b,
            ttft_ms: null,
            total_ms: 0,
            input_tokens: 0,
            output_tokens: 0,
            cost_usd: 0,
            error: null,
          },
        };
      })
    );

    void retrySide(runId, side, {
      onDelta: (text) => {
        setRuns((prev) =>
          prev.map((run) => {
            if (run.id !== runId) {
              return run;
            }
            return side === "a"
              ? { ...run, response_a: run.response_a + text }
              : { ...run, response_b: run.response_b + text };
          })
        );
      },
      onMetrics: (metrics) => {
        setRuns((prev) =>
          prev.map((run) => {
            if (run.id !== runId) {
              return run;
            }
            return side === "a"
              ? { ...run, metrics_a: metrics }
              : { ...run, metrics_b: metrics };
          })
        );
      },
      onError: (message) => {
        setRuns((prev) =>
          prev.map((run) => {
            if (run.id !== runId) {
              return run;
            }
            return side === "a"
              ? { ...run, metrics_a: { ...run.metrics_a, error: message } }
              : { ...run, metrics_b: { ...run.metrics_b, error: message } };
          })
        );
      },
    });
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitQuery();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitQuery();
    }
  }

  const canSend =
    Boolean(selectedDocument) &&
    readyIndexes.length > 0 &&
    Boolean(query.trim()) &&
    Boolean(indexAId) &&
    Boolean(modelA) &&
    (mode === "model_comparison" ? Boolean(modelB) : Boolean(indexBId) && indexBId !== indexAId);

  if (!selectedDocument) {
    return (
      <section className="flex h-full flex-col items-center justify-center border-b border-slate-800/80 bg-slate-950 p-6 text-center lg:border-r lg:border-b-0">
        <div className="max-w-md space-y-2 rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-6">
          <Columns2 className="mx-auto h-7 w-7 text-cyan-400/80" />
          <h2 className="text-sm font-semibold text-slate-200">Select or Upload a Document</h2>
          <p className="text-xs leading-relaxed text-slate-400">
            Choose one of the pre-indexed demo documents or upload your own file in the Left Pane to
            run side-by-side RAG evaluations.
          </p>
        </div>
      </section>
    );
  }

  return (
    <section className="flex h-full min-h-0 flex-col border-b border-slate-800/80 bg-slate-950 lg:border-r lg:border-b-0">
      <ArenaControls
        mode={mode}
        onModeChange={setMode}
        models={models}
        readyIndexes={readyIndexes}
        indexAId={indexAId}
        indexBId={indexBId}
        modelA={modelA}
        modelB={modelB}
        topK={topK}
        useReranker={useReranker}
        disabled={streaming}
        onIndexAChange={setIndexAId}
        onIndexBChange={setIndexBId}
        onModelAChange={setModelA}
        onModelBChange={setModelB}
        onTopKChange={setTopK}
        onUseRerankerChange={setUseReranker}
      />

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        {readyIndexes.length === 0 && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 px-3.5 py-2.5 text-xs text-amber-200">
            This document has no <span className="font-semibold">ready</span> index yet. Approve the
            Profiler configuration or wait for indexing to finish in the Left Pane.
          </div>
        )}

        {historyError && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200">
            {historyError}
          </div>
        )}

        {streamError && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200">
            {streamError}
          </div>
        )}

        {loadingRuns && runs.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-xs text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
            <span>Loading Arena run history...</span>
          </div>
        ) : runs.length === 0 && !activeRun ? (
          <div className="flex h-full min-h-[220px] flex-col items-center justify-center text-center">
            <div className="max-w-md space-y-2 rounded-2xl border border-dashed border-slate-800/90 bg-slate-900/25 p-6">
              <Columns2 className="mx-auto h-6 w-6 text-cyan-400/80" />
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                Dual-Mode Side-by-Side Arena
              </h3>
              <p className="text-xs leading-relaxed text-slate-400">
                Ask a grounded question about <span className="text-slate-200">{selectedDocument.filename}</span> to
                compare {mode === "model_comparison" ? "two models over shared retrieval" : "two chunking strategies side-by-side"}.
              </p>
            </div>
          </div>
        ) : (
          <>
            {runs.map((run) => (
              <ArenaRunCard
                key={run.id}
                run={run}
                streaming={false}
                retryingSide={retryingTarget?.runId === run.id ? retryingTarget.side : null}
                retryDisabled={streaming}
                onRetrySide={handleRetrySide}
                onSelectCitation={onSelectCitation}
              />
            ))}
            {activeRun && (
              <ArenaRunCard
                key={activeRun.id}
                run={activeRun}
                streaming={streaming}
                onSelectCitation={onSelectCitation}
              />
            )}
          </>
        )}
        <div ref={feedBottomRef} />
      </div>

      <form
        onSubmit={handleSubmit}
        className="shrink-0 border-t border-slate-800/90 bg-slate-950/95 p-3"
      >
        <div className="flex items-stretch gap-2">
          <textarea
            rows={2}
            value={query}
            disabled={streaming || readyIndexes.length === 0}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={
              readyIndexes.length > 0
                ? `Ask ${selectedDocument.filename} (Enter to run both sides, Shift+Enter for newline)...`
                : "Index a strategy first to enable Arena queries..."
            }
            className="min-h-[44px] max-h-32 flex-1 resize-none rounded-xl border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none disabled:opacity-50"
          />

          {streaming ? (
            <button
              type="button"
              onClick={abortStream}
              className="inline-flex shrink-0 self-stretch items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/15 px-3.5 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/25"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              <span>Stop</span>
            </button>
          ) : (
            <button
              type="submit"
              disabled={!canSend}
              className="inline-flex shrink-0 self-stretch items-center gap-1.5 rounded-xl bg-cyan-500 px-4 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Send className="h-3.5 w-3.5" />
              <span>Compare</span>
            </button>
          )}
        </div>
      </form>
    </section>
  );
}
