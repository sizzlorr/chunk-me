import { Columns2, Loader2, Send, Square } from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type UIEvent,
} from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ActiveCitationPreview,
  ArenaMode,
  ArenaRunRead,
  ArenaSide,
  DocumentSummary,
  ModelCatalogItem,
  SidePipelineConfig,
} from "../../api/types";
import { createSideConfig } from "../../utils/pipelineConfig";
import { ArenaControls, type ExperimentPresetId } from "./ArenaControls";
import { ArenaRunCard, type RetryModelOverride } from "./ArenaRunCard";
import { useArenaStream } from "./useArenaStream";

const ARENA_PAGE_SIZE = 10;

function isUnavailableModelError(errorMessage: string | null): boolean {
  if (!errorMessage) {
    return false;
  }
  const lower = errorMessage.toLowerCase();
  return (
    lower.includes("404") ||
    lower.includes("not_found") ||
    lower.includes("no longer available")
  );
}

interface CenterArenaPaneProps {
  selectedDocument: DocumentSummary | null;
  selectedRunId?: string | null;
  onSelectRun?: (runId: string | null) => void;
  onOpenTelemetry?: () => void;
  onRunsChange?: (
    runs: ArenaRunRead[],
    activeRun: ArenaRunRead | null,
    evaluating: boolean
  ) => void;
  onSelectCitation?: (preview: ActiveCitationPreview | null) => void;
}

export function CenterArenaPane({
  selectedDocument,
  selectedRunId = null,
  onSelectRun,
  onOpenTelemetry,
  onRunsChange,
  onSelectCitation,
}: CenterArenaPaneProps) {
  const [models, setModels] = useState<ModelCatalogItem[]>([]);
  const [runs, setRuns] = useState<ArenaRunRead[]>([]);
  const [loadingRuns, setLoadingRuns] = useState(false);
  const [loadingMoreRuns, setLoadingMoreRuns] = useState(false);
  const [hasMoreRuns, setHasMoreRuns] = useState(false);
  const [clearingHistory, setClearingHistory] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const [mode, setMode] = useState<ArenaMode>("model_comparison");
  const [indexAId, setIndexAId] = useState("");
  const [indexBId, setIndexBId] = useState("");
  const [modelA, setModelA] = useState("");
  const [modelB, setModelB] = useState("");
  const [judgeModel, setJudgeModel] = useState("gemini-3.5-flash-lite");
  const [configA, setConfigA] = useState<SidePipelineConfig>(() => createSideConfig());
  const [configB, setConfigB] = useState<SidePipelineConfig>(() => createSideConfig());
  const [activePreset, setActivePreset] = useState<ExperimentPresetId | null>("models");
  const [query, setQuery] = useState("");
  const [deletingRunId, setDeletingRunId] = useState<string | null>(null);

  const feedContainerRef = useRef<HTMLDivElement | null>(null);
  const topSentinelRef = useRef<HTMLDivElement | null>(null);
  const feedBottomRef = useRef<HTMLDivElement | null>(null);
  const shouldScrollToBottomRef = useRef(false);
  const pendingScrollRestoreRef = useRef<{
    prevScrollHeight: number;
    prevScrollTop: number;
  } | null>(null);
  const loadingMoreRef = useRef(false);
  const activeDocIdRef = useRef<string | null>(null);
  const requestSeqRef = useRef(0);
  const {
    streaming,
    evaluating,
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
        const preferredJudge =
          available.find((m) => m.id === "gemini-3.5-flash-lite") ?? first;
        if (preferredJudge) {
          setJudgeModel((prev) =>
            catalog.some((m) => m.id === prev && m.available) ? prev : preferredJudge.id
          );
        }
      } catch {
        // non-fatal; surfaced when user tries to run
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Sync default index selections and mode invariants when document or ready indexes change.
  useEffect(() => {
    if (readyIndexes.length === 0) {
      if (indexAId !== "") {
        setIndexAId("");
      }
      if (indexBId !== "") {
        setIndexBId("");
      }
      return;
    }

    const nextA = readyIndexes.some((idx) => idx.id === indexAId)
      ? indexAId
      : readyIndexes[0].id;

    if (mode === "strategy_comparison") {
      if (readyIndexes.length < 2) {
        setMode("model_comparison");
        if (nextA !== indexAId) {
          setIndexAId(nextA);
        }
        if (nextA !== indexBId) {
          setIndexBId(nextA);
        }
        return;
      }
      const nextB =
        readyIndexes.some((idx) => idx.id === indexBId) && indexBId !== nextA
          ? indexBId
          : (readyIndexes.find((idx) => idx.id !== nextA)?.id ?? nextA);
      if (nextA !== indexAId) {
        setIndexAId(nextA);
      }
      if (nextB !== indexBId) {
        setIndexBId(nextB);
      }
      return;
    }

    if (nextA !== indexAId) {
      setIndexAId(nextA);
    }
    if (nextA !== indexBId) {
      setIndexBId(nextA);
    }
  }, [indexAId, indexBId, mode, readyIndexes]);

  const selectedDocumentId = selectedDocument?.id ?? null;
  const indexIdsKey = (selectedDocument?.indexes ?? [])
    .map((idx) => idx.id)
    .sort()
    .join(",");
  activeDocIdRef.current = selectedDocumentId;

  // Load newest Arena history page when switching documents or changing index set.
  const loadHistory = useCallback(async (documentId: string) => {
    const reqSeq = ++requestSeqRef.current;
    loadingMoreRef.current = false;
    pendingScrollRestoreRef.current = null;
    shouldScrollToBottomRef.current = true;
    setLoadingRuns(true);
    setLoadingMoreRuns(false);
    setHasMoreRuns(false);
    setHistoryError(null);
    setRuns([]);

    try {
      const history = await apiClient.listArenaRuns(documentId, {
        limit: ARENA_PAGE_SIZE + 1,
      });
      if (reqSeq !== requestSeqRef.current) {
        return;
      }
      const nextRuns = history.slice(0, ARENA_PAGE_SIZE).reverse();
      setHasMoreRuns(history.length > ARENA_PAGE_SIZE);
      // Display oldest -> newest so the latest trial sits at the bottom.
      setRuns(nextRuns);
      onSelectRun?.(nextRuns[nextRuns.length - 1]?.id ?? null);
    } catch (err) {
      if (reqSeq !== requestSeqRef.current) {
        return;
      }
      shouldScrollToBottomRef.current = false;
      setHistoryError(err instanceof ApiError ? err.detail : "Failed to load Arena history.");
    } finally {
      if (reqSeq === requestSeqRef.current) {
        setLoadingRuns(false);
      }
    }
  }, [onSelectRun]);

  const loadOlderRuns = useCallback(async () => {
    if (
      !selectedDocumentId ||
      !hasMoreRuns ||
      loadingMoreRef.current ||
      loadingRuns ||
      shouldScrollToBottomRef.current ||
      runs.length === 0
    ) {
      return;
    }

    const oldest = runs[0];
    const reqSeq = requestSeqRef.current;
    loadingMoreRef.current = true;
    setLoadingMoreRuns(true);

    try {
      const olderPage = await apiClient.listArenaRuns(selectedDocumentId, {
        limit: ARENA_PAGE_SIZE + 1,
        beforeCreatedAt: oldest.created_at,
        beforeId: oldest.id,
      });
      if (
        reqSeq !== requestSeqRef.current ||
        activeDocIdRef.current !== selectedDocumentId
      ) {
        return;
      }

      const nextHasMore = olderPage.length > ARENA_PAGE_SIZE;
      const olderChronological = olderPage.slice(0, ARENA_PAGE_SIZE).reverse();
      if (feedContainerRef.current) {
        pendingScrollRestoreRef.current = {
          prevScrollHeight: feedContainerRef.current.scrollHeight,
          prevScrollTop: feedContainerRef.current.scrollTop,
        };
      }
      setHasMoreRuns(nextHasMore);
      setRuns((prev) => {
        const seen = new Set(prev.map((item) => item.id));
        const uniqueOlder = olderChronological.filter((item) => !seen.has(item.id));
        return uniqueOlder.length > 0 ? [...uniqueOlder, ...prev] : prev;
      });
    } catch (err) {
      if (reqSeq === requestSeqRef.current) {
        setHistoryError(err instanceof ApiError ? err.detail : "Failed to load older runs.");
      }
    } finally {
      if (reqSeq === requestSeqRef.current) {
        loadingMoreRef.current = false;
        setLoadingMoreRuns(false);
      }
    }
  }, [hasMoreRuns, loadingRuns, runs, selectedDocumentId]);

  useEffect(() => {
    clearActiveRun();
    if (!selectedDocumentId) {
      requestSeqRef.current += 1;
      setRuns([]);
      setHasMoreRuns(false);
      setLoadingMoreRuns(false);
      onSelectRun?.(null);
      return;
    }
    void loadHistory(selectedDocumentId);
  }, [clearActiveRun, indexIdsKey, loadHistory, onSelectRun, selectedDocumentId]);

  useEffect(() => {
    onRunsChange?.(runs, activeRun, evaluating);
  }, [activeRun, evaluating, onRunsChange, runs]);

  useEffect(() => {
    if (activeRun && !activeRun.id.startsWith("pending-")) {
      onSelectRun?.(activeRun.id);
    }
  }, [activeRun, onSelectRun]);

  // Keep viewport anchored when prepending older runs, or snap to bottom on document switch.
  useLayoutEffect(() => {
    const container = feedContainerRef.current;
    if (!container) {
      return;
    }

    if (pendingScrollRestoreRef.current) {
      const { prevScrollHeight, prevScrollTop } = pendingScrollRestoreRef.current;
      container.scrollTop = prevScrollTop + (container.scrollHeight - prevScrollHeight);
      pendingScrollRestoreRef.current = null;
      return;
    }

    if (shouldScrollToBottomRef.current && !loadingRuns) {
      container.scrollTop = container.scrollHeight;
      const rafId = window.requestAnimationFrame(() => {
        if (feedContainerRef.current) {
          feedContainerRef.current.scrollTop = feedContainerRef.current.scrollHeight;
        }
        shouldScrollToBottomRef.current = false;
      });
      return () => {
        window.cancelAnimationFrame(rafId);
      };
    }
  }, [runs, loadingRuns, selectedDocumentId]);

  // Upward infinite-scroll observer near the top of the Arena feed.
  useEffect(() => {
    const root = feedContainerRef.current;
    const target = topSentinelRef.current;
    if (!root || !target || !hasMoreRuns) {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting && !shouldScrollToBottomRef.current) {
          void loadOlderRuns();
        }
      },
      {
        root,
        rootMargin: "120px 0px 0px 0px",
        threshold: 0,
      }
    );

    observer.observe(target);
    return () => observer.disconnect();
  }, [hasMoreRuns, loadOlderRuns]);

  function handleFeedScroll(event: UIEvent<HTMLDivElement>) {
    if (!shouldScrollToBottomRef.current && hasMoreRuns && event.currentTarget.scrollTop < 120) {
      void loadOlderRuns();
    }
  }

  useEffect(() => {
    if (streaming || activeRun) {
      feedBottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [activeRun, streaming]);

  function handleModeChange(nextMode: ArenaMode) {
    setActivePreset(null);
    const availableModels = models.filter((m) => m.available);

    switch (nextMode) {
      case "model_comparison": {
        setMode("model_comparison");
        setIndexBId(indexAId);
        setConfigB({ ...configA });
        if (modelA && modelB === modelA) {
          const alt = availableModels.find((m) => m.id !== modelA);
          if (alt) {
            setModelB(alt.id);
          }
        }
        break;
      }
      case "strategy_comparison": {
        if (readyIndexes.length < 2) {
          return;
        }
        setMode("strategy_comparison");
        setModelB(modelA);
        setConfigB({ ...configA });
        if (!indexBId || indexBId === indexAId) {
          const altIndex = readyIndexes.find((idx) => idx.id !== indexAId)?.id ?? indexAId;
          setIndexBId(altIndex);
        }
        break;
      }
      case "ablation": {
        setMode("ablation");
        setIndexBId(indexAId);
        setModelB(modelA);
        break;
      }
    }
  }

  function handleSelectPreset(preset: ExperimentPresetId) {
    if (preset === "strategies" && readyIndexes.length < 2) {
      return;
    }
    setActivePreset(preset);
    const primaryIdx = indexAId || readyIndexes[0]?.id || "";
    const availableModels = models.filter((m) => m.available);

    switch (preset) {
      case "models": {
        setMode("model_comparison");
        setIndexAId(primaryIdx);
        setIndexBId(primaryIdx);
        if (modelA && modelB === modelA) {
          const alt = availableModels.find((m) => m.id !== modelA);
          if (alt) {
            setModelB(alt.id);
          }
        }
        setConfigA(createSideConfig());
        setConfigB(createSideConfig());
        break;
      }
      case "strategies": {
        setMode("strategy_comparison");
        const first = readyIndexes[0].id;
        const second = readyIndexes.find((idx) => idx.id !== first)?.id ?? first;
        setIndexAId(first);
        setIndexBId(second);
        setModelB(modelA);
        setConfigA(createSideConfig());
        setConfigB(createSideConfig());
        break;
      }
      case "hybrid_vs_dense": {
        setMode("ablation");
        setIndexAId(primaryIdx);
        setIndexBId(primaryIdx);
        setModelB(modelA);
        setConfigA(createSideConfig({ retrieval_mode: "hybrid_rrf" }));
        setConfigB(createSideConfig({ retrieval_mode: "dense_only" }));
        break;
      }
      case "rerank_on_vs_off": {
        setMode("ablation");
        setIndexAId(primaryIdx);
        setIndexBId(primaryIdx);
        setModelB(modelA);
        setConfigA(createSideConfig({ use_reranker: true }));
        setConfigB(createSideConfig({ use_reranker: false }));
        break;
      }
      case "hydration_on_vs_off": {
        setMode("ablation");
        const pcIndex = readyIndexes.find((idx) => idx.strategy === "parent_child");
        const targetIdx = pcIndex?.id ?? primaryIdx;
        setIndexAId(targetIdx);
        setIndexBId(targetIdx);
        setModelB(modelA);
        setConfigA(createSideConfig({ hydrate_parents: true }));
        setConfigB(createSideConfig({ hydrate_parents: false }));
        break;
      }
      case "citations_strict_vs_free": {
        setMode("ablation");
        setIndexAId(primaryIdx);
        setIndexBId(primaryIdx);
        setModelB(modelA);
        setConfigA(createSideConfig({ strict_citations: true }));
        setConfigB(createSideConfig({ strict_citations: false }));
        break;
      }
    }
  }

  const isConfigValid =
    Boolean(indexAId && modelA) &&
    (mode === "model_comparison"
      ? Boolean(modelB)
      : mode === "strategy_comparison"
        ? Boolean(indexBId) && indexAId !== indexBId
        : true);

  async function submitQuery(overrideQuery?: string) {
    if (!selectedDocument || streaming) {
      return;
    }
    const trimmed = (overrideQuery ?? query).trim();
    if (!trimmed || !isConfigValid) {
      return;
    }

    const effectiveIndexBId =
      mode === "model_comparison" ? null : mode === "ablation" ? indexAId : indexBId;
    const effectiveModelB = mode === "model_comparison" ? modelB : modelA;
    const effectiveConfigB = mode === "ablation" ? configB : configA;

    if (overrideQuery === undefined) {
      setQuery("");
    }
    await startStream(
      {
        document_id: selectedDocument.id,
        mode,
        query: trimmed,
        index_a_id: indexAId,
        index_b_id: effectiveIndexBId,
        model_a: modelA,
        model_b: effectiveModelB,
        top_k: configA.top_k,
        use_reranker: configA.use_reranker,
        rrf_k: configA.rrf_k,
        temperature: configA.temperature,
        config_a: configA,
        config_b: effectiveConfigB,
        judge_model: judgeModel || null,
      },
      {
        onComplete: (completedRun) => {
          setRuns((prev) => [...prev, completedRun]);
          onSelectRun?.(completedRun.id);
          clearActiveRun();
        },
      }
    );
  }

  function getFallbackRetryModel(
    runModel: string,
    errorMessage: string | null,
    selectedModelId: string
  ): RetryModelOverride | null {
    if (!selectedModelId || selectedModelId === runModel) {
      return null;
    }
    const stillInCatalog = models.some((m) => m.id === runModel && m.available);
    if (stillInCatalog && !isUnavailableModelError(errorMessage)) {
      return null;
    }
    const replacement = models.find((m) => m.id === selectedModelId && m.available);
    if (!replacement) {
      return null;
    }
    return {
      id: replacement.id,
      label: replacement.label.replace(/\s*\(OpenRouter\)\s*$/i, ""),
    };
  }

  function handleRetrySide(runId: string, side: ArenaSide, overrideModel?: string) {
    if (streaming) {
      return;
    }

    setRuns((prev) =>
      prev.map((run) => {
        if (run.id !== runId) {
          return run;
        }
        if (side === "a") {
          const nextModel = overrideModel ?? run.model_a;
          return {
            ...run,
            model_a: nextModel,
            response_a: "",
            metrics_a: {
              ...run.metrics_a,
              model: nextModel,
              ttft_ms: null,
              total_ms: 0,
              input_tokens: 0,
              output_tokens: 0,
              cost_usd: 0,
              error: null,
            },
          };
        }
        const nextModel = overrideModel ?? run.model_b;
        return {
          ...run,
          model_b: nextModel,
          response_b: "",
          metrics_b: {
            ...run.metrics_b,
            model: nextModel,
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

    void retrySide(
      runId,
      side,
      {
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
        onEvalResult: (evalResult) => {
          setRuns((prev) =>
            prev.map((run) => (run.id === runId ? { ...run, eval_result: evalResult } : run))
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
      },
      judgeModel || null,
      overrideModel ?? null
    );
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitQuery();
  }

  async function handleClearHistory() {
    if (!selectedDocument || streaming || clearingHistory) {
      return;
    }
    setClearingHistory(true);
    setHistoryError(null);
    try {
      await apiClient.clearArenaRuns(selectedDocument.id);
      setRuns([]);
      setHasMoreRuns(false);
      setLoadingMoreRuns(false);
      clearActiveRun();
      onSelectRun?.(null);
      onSelectCitation?.(null);
    } catch (err) {
      setHistoryError(err instanceof ApiError ? err.detail : "Failed to clear Arena history.");
    } finally {
      setClearingHistory(false);
    }
  }

  async function handleDeleteRun(runId: string) {
    if (streaming || deletingRunId) {
      return;
    }
    setDeletingRunId(runId);
    setHistoryError(null);
    try {
      await apiClient.deleteArenaRun(runId);
      setRuns((prev) => prev.filter((item) => item.id !== runId));
      if (selectedRunId === runId) {
        onSelectRun?.(null);
        onSelectCitation?.(null);
      }
    } catch (err) {
      setHistoryError(err instanceof ApiError ? err.detail : "Failed to remove Arena run.");
    } finally {
      setDeletingRunId(null);
    }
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
    isConfigValid;

  if (!selectedDocument) {
    return (
      <section className="flex h-full flex-col items-center justify-center border-b border-slate-800/80 bg-slate-950 px-8 py-6 text-center lg:border-b-0">
        <div className="max-w-md space-y-2 rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-6">
          <Columns2 className="mx-auto h-7 w-7 text-cyan-400/80" />
          <h2 className="text-base font-semibold text-slate-200">Select or Upload a Document</h2>
          <p className="text-sm leading-relaxed text-slate-400">
            Choose one of the pre-indexed demo documents or upload your own file in the Left Pane to
            run side-by-side RAG evaluations.
          </p>
        </div>
      </section>
    );
  }

  return (
    <section className="flex h-full min-h-0 flex-col border-b border-slate-800/80 bg-slate-950 lg:border-b-0">
      <ArenaControls
        models={models}
        readyIndexes={readyIndexes}
        mode={mode}
        indexAId={indexAId}
        indexBId={indexBId}
        modelA={modelA}
        modelB={modelB}
        judgeModel={judgeModel}
        configA={configA}
        configB={configB}
        activePreset={activePreset}
        disabled={streaming}
        runCount={runs.length}
        clearingHistory={clearingHistory}
        onModeChange={handleModeChange}
        onIndexAChange={(id) => {
          if (mode === "strategy_comparison") {
            if (id === indexBId) {
              setIndexBId(indexAId);
            }
            setIndexAId(id);
          } else {
            setIndexAId(id);
            setIndexBId(id);
          }
          setActivePreset(null);
        }}
        onIndexBChange={(id) => {
          if (mode === "strategy_comparison") {
            if (id === indexAId) {
              setIndexAId(indexBId);
            }
            setIndexBId(id);
          } else {
            setIndexAId(id);
            setIndexBId(id);
          }
          setActivePreset(null);
        }}
        onModelAChange={(id) => {
          setModelA(id);
          if (mode !== "model_comparison") {
            setModelB(id);
          }
          setActivePreset(null);
        }}
        onModelBChange={(id) => {
          if (mode === "model_comparison") {
            setModelB(id);
          } else {
            setModelA(id);
            setModelB(id);
          }
          setActivePreset(null);
        }}
        onJudgeModelChange={setJudgeModel}
        onConfigAChange={(next) => {
          setConfigA(next);
          if (mode !== "ablation") {
            setConfigB({ ...next });
          }
          setActivePreset(null);
        }}
        onConfigBChange={(next) => {
          if (mode === "ablation") {
            setConfigB(next);
          } else {
            setConfigA({ ...next });
            setConfigB(next);
          }
          setActivePreset(null);
        }}
        onSelectPreset={handleSelectPreset}
        onClearHistory={() => void handleClearHistory()}
      />

      <div
        ref={feedContainerRef}
        onScroll={handleFeedScroll}
        className="min-h-0 flex-1 overflow-y-auto px-8 py-4"
      >
        <div className="mx-auto flex min-h-full w-full max-w-7xl flex-col space-y-4">
        {readyIndexes.length === 0 && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 px-4 py-3 text-sm text-amber-200">
            This document has no <span className="font-semibold">ready</span> index yet. Approve the
            Profiler configuration or wait for indexing to finish in the Left Pane.
          </div>
        )}

        {historyError && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200">
            {historyError}
          </div>
        )}

        {streamError && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200">
            {streamError}
          </div>
        )}

        {loadingRuns && runs.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
            <span>Loading Arena run history...</span>
          </div>
        ) : runs.length === 0 && !activeRun ? (
          <div className="flex min-h-[220px] flex-1 flex-col items-center justify-center text-center">
            <div className="max-w-md space-y-2 rounded-2xl border border-dashed border-slate-800/90 bg-slate-900/25 p-6">
              <Columns2 className="mx-auto h-6 w-6 text-cyan-400/80" />
              <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-200">
                RAG Experiment &amp; Comparison Arena
              </h3>
              <p className="text-sm leading-relaxed text-slate-400">
                Ask a grounded question about <span className="text-slate-200">{selectedDocument.filename}</span> to
                compare{" "}
                {mode === "model_comparison"
                  ? "two models over shared retrieval"
                  : mode === "strategy_comparison"
                    ? "two chunking strategies side-by-side"
                    : "Side A and Side B pipeline settings side-by-side"}
                .
              </p>
            </div>
          </div>
        ) : (
          <>
            <div ref={topSentinelRef} className="flex justify-center">
              {loadingMoreRuns ? (
                <div className="inline-flex items-center gap-2 rounded-full border border-slate-800 bg-slate-900/70 px-3 py-1 text-xs text-slate-400">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400" />
                  <span>Loading older runs...</span>
                </div>
              ) : hasMoreRuns ? (
                <button
                  type="button"
                  onClick={() => void loadOlderRuns()}
                  className="rounded-full border border-slate-800 bg-slate-900/60 px-3 py-1 text-xs text-slate-400 transition hover:border-slate-700 hover:text-slate-200"
                >
                  Load older runs
                </button>
              ) : runs.length > ARENA_PAGE_SIZE ? (
                <span className="text-xs text-slate-600">Beginning of Arena history</span>
              ) : null}
            </div>

            {runs.map((run) => (
              <ArenaRunCard
                key={run.id}
                run={run}
                documentFilename={selectedDocument.filename}
                models={models}
                streaming={false}
                evaluating={retryingTarget?.runId === run.id && evaluating}
                selected={selectedRunId === run.id}
                retryingSide={retryingTarget?.runId === run.id ? retryingTarget.side : null}
                retryDisabled={streaming}
                rerunDisabled={streaming || evaluating || !isConfigValid}
                deleting={deletingRunId === run.id}
                deleteDisabled={streaming || evaluating || deletingRunId !== null}
                fallbackModelA={getFallbackRetryModel(run.model_a, run.metrics_a.error, modelA)}
                fallbackModelB={getFallbackRetryModel(run.model_b, run.metrics_b.error, modelB)}
                onSelectRun={() => onSelectRun?.(run.id)}
                onOpenTelemetry={onOpenTelemetry}
                onRerun={() => void submitQuery(run.query)}
                onDelete={() => void handleDeleteRun(run.id)}
                onRetrySide={handleRetrySide}
                onSelectCitation={onSelectCitation}
              />
            ))}
            {activeRun && (
              <ArenaRunCard
                key={activeRun.id}
                run={activeRun}
                documentFilename={selectedDocument.filename}
                models={models}
                streaming={streaming}
                evaluating={evaluating}
                selected={selectedRunId === activeRun.id}
                onSelectRun={() => onSelectRun?.(activeRun.id)}
                onOpenTelemetry={onOpenTelemetry}
                onSelectCitation={onSelectCitation}
              />
            )}
          </>
        )}
        <div ref={feedBottomRef} />
        </div>
      </div>

      <form
        onSubmit={handleSubmit}
        className="shrink-0 border-t border-slate-800/90 bg-slate-950/95 px-8 py-3"
      >
        <div className="mx-auto flex w-full max-w-7xl items-stretch gap-2">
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
            className="min-h-[48px] max-h-36 flex-1 resize-none rounded-xl border border-slate-800 bg-slate-900 px-3.5 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none disabled:opacity-50"
          />

          {streaming ? (
            <button
              type="button"
              onClick={abortStream}
              className="inline-flex shrink-0 self-stretch items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/15 px-4 text-sm font-semibold text-rose-200 transition hover:bg-rose-500/25"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              <span>Stop</span>
            </button>
          ) : (
            <button
              type="submit"
              disabled={!canSend}
              className="inline-flex shrink-0 self-stretch items-center gap-1.5 rounded-xl border border-transparent bg-cyan-500 px-4 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:border-slate-800 disabled:bg-slate-800/90 disabled:text-slate-500 disabled:hover:bg-slate-800/90"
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
