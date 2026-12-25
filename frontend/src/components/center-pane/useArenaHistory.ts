import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type UIEvent,
} from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ActiveCitationPreview,
  ArenaEvalResult,
  ArenaMode,
  ArenaRunRead,
  ArenaSide,
  ModelCatalogItem,
  SideMetrics,
  SidePipelineConfig,
} from "../../api/types";
import { createSideConfig } from "../../utils/pipelineConfig";
import { buildArenaFeedEntries } from "./arenaFeedGroups";

export const ARENA_PAGE_SIZE = 10;
export const ARENA_INITIAL_PAGE_SIZE = 30;
const MAX_INITIAL_AUTOFILL_PAGES = 4;

interface UseArenaHistoryOptions {
  isVisible?: boolean;
  selectedDocumentId: string | null;
  selectedRunId: string | null;
  indexIdsKey: string;
  models: ModelCatalogItem[];
  indexNameById?: ReadonlyMap<string, string>;
  mode: ArenaMode;
  configA: SidePipelineConfig;
  configB: SidePipelineConfig;
  judgeModel: string;
  runEval: boolean;
  activeRun: ArenaRunRead | null;
  streaming: boolean;
  evaluating: boolean;
  retrySide: (
    runId: string,
    side: ArenaSide,
    callbacks: {
      onDelta: (text: string) => void;
      onMetrics: (metrics: SideMetrics) => void;
      onEvalResult: (evalResult: ArenaEvalResult) => void;
      onError: (message: string) => void;
    },
    options: {
      judgeModel: string | null;
      overrideModel: string | null;
      config: SidePipelineConfig;
      temperature: number;
      runEval: boolean;
    }
  ) => Promise<void>;
  clearActiveRun: () => void;
  onSelectRun?: (runId: string | null) => void;
  onRunsChange?: (
    runs: ArenaRunRead[],
    activeRun: ArenaRunRead | null,
    evaluating: boolean
  ) => void;
  onSelectCitation?: (preview: ActiveCitationPreview | null) => void;
}

export function useArenaHistory({
  isVisible = true,
  selectedDocumentId,
  selectedRunId,
  indexIdsKey,
  models,
  indexNameById,
  mode,
  configA,
  configB,
  judgeModel,
  runEval,
  activeRun,
  streaming,
  evaluating,
  retrySide,
  clearActiveRun,
  onSelectRun,
  onRunsChange,
  onSelectCitation,
}: UseArenaHistoryOptions) {
  const [runs, setRuns] = useState<ArenaRunRead[]>([]);
  const [loadingRuns, setLoadingRuns] = useState(false);
  const [initialHydrating, setInitialHydrating] = useState<boolean>(() =>
    Boolean(selectedDocumentId)
  );
  const [loadingMoreRuns, setLoadingMoreRuns] = useState(false);
  const [hasMoreRuns, setHasMoreRuns] = useState(false);
  const [expandedRunIds, setExpandedRunIds] = useState<Set<string>>(() => new Set());
  const [expandedBatchIds, setExpandedBatchIds] = useState<Set<string>>(() => new Set());
  const [clearingHistory, setClearingHistory] = useState(false);
  const [deletingRunId, setDeletingRunId] = useState<string | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const feedContainerRef = useRef<HTMLDivElement | null>(null);
  const topSentinelRef = useRef<HTMLDivElement | null>(null);
  const feedBottomRef = useRef<HTMLDivElement | null>(null);
  const shouldScrollToBottomRef = useRef(false);
  const pendingScrollRestoreRef = useRef<{
    prevScrollHeight: number;
    prevScrollTop: number;
  } | null>(null);
  const loadingMoreRef = useRef(false);
  const initialAutofillPagesRef = useRef(0);
  const savedScrollTopRef = useRef<number | null>(null);
  const wasVisibleRef = useRef<boolean>(isVisible);
  const activeDocIdRef = useRef<string | null>(selectedDocumentId);
  activeDocIdRef.current = selectedDocumentId;
  const requestSeqRef = useRef(0);

  const toggleRunExpanded = useCallback((runId: string) => {
    setExpandedRunIds((prev) => {
      const next = new Set(prev);
      if (next.has(runId)) next.delete(runId);
      else next.add(runId);
      return next;
    });
  }, []);

  const toggleBatchExpanded = useCallback((batchId: string) => {
    setExpandedBatchIds((prev) => {
      const next = new Set(prev);
      if (next.has(batchId)) next.delete(batchId);
      else next.add(batchId);
      return next;
    });
  }, []);

  const expandRun = useCallback((runId: string) => {
    setExpandedRunIds((prev) => {
      if (prev.has(runId)) return prev;
      const next = new Set(prev);
      next.add(runId);
      return next;
    });
  }, []);

  const activeBatchId = activeRun?.batch_id?.trim() || null;

  useEffect(() => {
    setExpandedBatchIds(new Set());
  }, [selectedDocumentId]);

  useEffect(() => {
    if (!activeBatchId) return;
    setExpandedBatchIds((prev) => {
      if (prev.has(activeBatchId)) return prev;
      const next = new Set(prev);
      next.add(activeBatchId);
      return next;
    });
  }, [activeBatchId]);

  const feedEntries = useMemo(
    () => buildArenaFeedEntries(runs, activeRun, models, indexNameById),
    [runs, activeRun, models, indexNameById]
  );

  const batchIdsInFeed = useMemo(
    () => feedEntries.filter((entry) => entry.kind === "batch").map((entry) => entry.batchId),
    [feedEntries]
  );

  const loadHistory = useCallback(
    async (documentId: string) => {
      const reqSeq = ++requestSeqRef.current;
      loadingMoreRef.current = false;
      initialAutofillPagesRef.current = 0;
      savedScrollTopRef.current = null;
      pendingScrollRestoreRef.current = null;
      shouldScrollToBottomRef.current = true;
      setInitialHydrating(true);
      setLoadingRuns(true);
      setLoadingMoreRuns(false);
      setHasMoreRuns(false);
      setHistoryError(null);
      setRuns([]);
      setExpandedRunIds(new Set());

      try {
        const history = await apiClient.listArenaRuns(documentId, {
          limit: ARENA_INITIAL_PAGE_SIZE + 1,
        });
        if (reqSeq !== requestSeqRef.current) return;
        const nextRuns = history.slice(0, ARENA_INITIAL_PAGE_SIZE).reverse();
        setHasMoreRuns(history.length > ARENA_INITIAL_PAGE_SIZE);
        setRuns(nextRuns);
        setExpandedRunIds(
          nextRuns.length > 0 ? new Set([nextRuns[nextRuns.length - 1].id]) : new Set()
        );
        onSelectRun?.(nextRuns[nextRuns.length - 1]?.id ?? null);
        if (nextRuns.length === 0) {
          shouldScrollToBottomRef.current = false;
          setInitialHydrating(false);
        }
      } catch (err) {
        if (reqSeq !== requestSeqRef.current) return;
        shouldScrollToBottomRef.current = false;
        setInitialHydrating(false);
        setHistoryError(err instanceof ApiError ? err.detail : "Failed to load Arena history.");
      } finally {
        if (reqSeq === requestSeqRef.current) {
          setLoadingRuns(false);
        }
      }
    },
    [onSelectRun]
  );

  const loadOlderRuns = useCallback(
    async (options?: { forInitialFill?: boolean }) => {
      const forInitialFill = options?.forInitialFill ?? false;
      if (
        !selectedDocumentId ||
        !hasMoreRuns ||
        loadingMoreRef.current ||
        loadingRuns ||
        (!forInitialFill && shouldScrollToBottomRef.current) ||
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
        if (reqSeq !== requestSeqRef.current || activeDocIdRef.current !== selectedDocumentId) {
          return;
        }

        const nextHasMore = olderPage.length > ARENA_PAGE_SIZE;
        const olderChronological = olderPage.slice(0, ARENA_PAGE_SIZE).reverse();
        if (!forInitialFill && feedContainerRef.current) {
          pendingScrollRestoreRef.current = {
            prevScrollHeight: feedContainerRef.current.scrollHeight,
            prevScrollTop: feedContainerRef.current.scrollTop,
          };
        }
        const seen = new Set(runs.map((item) => item.id));
        const uniqueOlder = olderChronological.filter((item) => !seen.has(item.id));
        if (uniqueOlder.length === 0) {
          setHasMoreRuns(false);
          return;
        }
        setHasMoreRuns(nextHasMore);
        setRuns((prev) => {
          const prevSeen = new Set(prev.map((item) => item.id));
          const deduped = uniqueOlder.filter((item) => !prevSeen.has(item.id));
          return deduped.length > 0 ? [...deduped, ...prev] : prev;
        });
      } catch (err) {
        if (reqSeq === requestSeqRef.current) {
          if (forInitialFill) {
            shouldScrollToBottomRef.current = false;
            setInitialHydrating(false);
          }
          setHistoryError(err instanceof ApiError ? err.detail : "Failed to load older runs.");
        }
      } finally {
        if (reqSeq === requestSeqRef.current) {
          loadingMoreRef.current = false;
          setLoadingMoreRuns(false);
        }
      }
    },
    [hasMoreRuns, loadingRuns, runs, selectedDocumentId]
  );

  useEffect(() => {
    clearActiveRun();
    if (!selectedDocumentId) {
      requestSeqRef.current += 1;
      savedScrollTopRef.current = null;
      setInitialHydrating(false);
      setRuns([]);
      setExpandedRunIds(new Set());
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

  useLayoutEffect(() => {
    const container = feedContainerRef.current;
    const becameVisible = isVisible && !wasVisibleRef.current;
    wasVisibleRef.current = isVisible;
    if (!container) return;

    if (becameVisible && !initialHydrating && savedScrollTopRef.current !== null) {
      container.scrollTop = savedScrollTopRef.current;
    }

    if (pendingScrollRestoreRef.current) {
      const { prevScrollHeight, prevScrollTop } = pendingScrollRestoreRef.current;
      container.scrollTop = prevScrollTop + (container.scrollHeight - prevScrollHeight);
      savedScrollTopRef.current = container.scrollTop;
      pendingScrollRestoreRef.current = null;
      return;
    }

    if (initialHydrating && !loadingRuns && !loadingMoreRuns && isVisible) {
      if (runs.length === 0) {
        shouldScrollToBottomRef.current = false;
        setInitialHydrating(false);
        return;
      }

      const needsMoreToFill =
        hasMoreRuns &&
        initialAutofillPagesRef.current < MAX_INITIAL_AUTOFILL_PAGES &&
        container.clientHeight > 0 &&
        container.scrollHeight <= container.clientHeight + 120;
      if (needsMoreToFill) {
        initialAutofillPagesRef.current += 1;
        void loadOlderRuns({ forInitialFill: true });
        return;
      }

      container.scrollTop = container.scrollHeight;
      savedScrollTopRef.current = container.scrollTop;
      const rafId = window.requestAnimationFrame(() => {
        if (feedContainerRef.current) {
          feedContainerRef.current.scrollTop = feedContainerRef.current.scrollHeight;
          savedScrollTopRef.current = feedContainerRef.current.scrollTop;
        }
        shouldScrollToBottomRef.current = false;
        setInitialHydrating(false);
      });
      return () => {
        window.cancelAnimationFrame(rafId);
      };
    }
  }, [
    runs,
    loadingRuns,
    loadingMoreRuns,
    hasMoreRuns,
    initialHydrating,
    isVisible,
    selectedDocumentId,
    loadOlderRuns,
  ]);

  useEffect(() => {
    const root = feedContainerRef.current;
    const target = topSentinelRef.current;
    if (!root || !target || !hasMoreRuns || !isVisible || initialHydrating) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting && !shouldScrollToBottomRef.current) {
          void loadOlderRuns();
        }
      },
      { root, rootMargin: "120px 0px 0px 0px", threshold: 0 }
    );
    observer.observe(target);
    return () => observer.disconnect();
  }, [hasMoreRuns, initialHydrating, isVisible, loadOlderRuns]);

  function handleFeedScroll(event: UIEvent<HTMLDivElement>) {
    if (isVisible && !initialHydrating) {
      savedScrollTopRef.current = event.currentTarget.scrollTop;
    }
    if (
      !initialHydrating &&
      isVisible &&
      !shouldScrollToBottomRef.current &&
      hasMoreRuns &&
      event.currentTarget.scrollTop < 120
    ) {
      void loadOlderRuns();
    }
  }

  useEffect(() => {
    if (streaming || activeRun) {
      feedBottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [activeRun, streaming]);

  const appendCompletedRun = useCallback(
    (completedRun: ArenaRunRead) => {
      setRuns((prev) => [...prev, completedRun]);
      setExpandedRunIds(new Set([completedRun.id]));
      onSelectRun?.(completedRun.id);
      clearActiveRun();
    },
    [clearActiveRun, onSelectRun]
  );

  function handleSelectBatchRun(runId: string) {
    expandRun(runId);
    onSelectRun?.(runId);
    window.requestAnimationFrame(() => {
      const card = window.document.querySelector(`[data-run-id="${runId}"]`);
      if (card instanceof HTMLElement) {
        card.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
  }

  function handleRetrySide(runId: string, side: ArenaSide, overrideModel?: string) {
    if (streaming) return;
    expandRun(runId);
    const targetRun = runs.find((run) => run.id === runId);
    const storedSideConfig =
      side === "a" ? targetRun?.config_a : (targetRun?.config_b ?? targetRun?.config_a);
    const activeSideConfig = side === "a" ? configA : mode === "ablation" ? configB : configA;
    const baseRetryConfig = storedSideConfig
      ? createSideConfig(storedSideConfig)
      : createSideConfig();
    const effectiveRetryConfig: SidePipelineConfig = {
      ...baseRetryConfig,
      temperature: activeSideConfig.temperature,
      max_tokens: activeSideConfig.max_tokens,
      strict_citations: activeSideConfig.strict_citations,
      include_metadata_headers: activeSideConfig.include_metadata_headers,
    };

    setRuns((prev) =>
      prev.map((run) => {
        if (run.id !== runId) return run;
        if (side === "a") {
          const nextModel = overrideModel ?? run.model_a;
          return {
            ...run,
            model_a: nextModel,
            config_a: effectiveRetryConfig,
            eval_result: null,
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
          config_b: effectiveRetryConfig,
          eval_result: null,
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
            prev.map((run) =>
              run.id !== runId
                ? run
                : side === "a"
                  ? { ...run, response_a: run.response_a + text }
                  : { ...run, response_b: run.response_b + text }
            )
          );
        },
        onMetrics: (metrics) => {
          setRuns((prev) =>
            prev.map((run) =>
              run.id !== runId
                ? run
                : side === "a"
                  ? { ...run, metrics_a: metrics }
                  : { ...run, metrics_b: metrics }
            )
          );
        },
        onEvalResult: (evalResult) => {
          setRuns((prev) =>
            prev.map((run) => (run.id === runId ? { ...run, eval_result: evalResult } : run))
          );
        },
        onError: (message) => {
          setRuns((prev) =>
            prev.map((run) =>
              run.id !== runId
                ? run
                : side === "a"
                  ? { ...run, metrics_a: { ...run.metrics_a, error: message } }
                  : { ...run, metrics_b: { ...run.metrics_b, error: message } }
            )
          );
        },
      },
      {
        judgeModel: judgeModel || null,
        overrideModel: overrideModel ?? null,
        config: effectiveRetryConfig,
        temperature: effectiveRetryConfig.temperature,
        runEval,
      }
    );
  }

  async function handleClearHistory() {
    if (!selectedDocumentId || streaming || clearingHistory) return;
    setClearingHistory(true);
    setHistoryError(null);
    try {
      await apiClient.clearArenaRuns(selectedDocumentId);
      setRuns([]);
      setExpandedRunIds(new Set());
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
    if (streaming || deletingRunId) return;
    setDeletingRunId(runId);
    setHistoryError(null);
    try {
      await apiClient.deleteArenaRun(runId);
      setRuns((prev) => prev.filter((item) => item.id !== runId));
      setExpandedRunIds((prev) => {
        if (!prev.has(runId)) return prev;
        const next = new Set(prev);
        next.delete(runId);
        return next;
      });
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

  return {
    runs,
    loadingRuns,
    initialHydrating,
    loadingMoreRuns,
    hasMoreRuns,
    expandedRunIds,
    setExpandedRunIds,
    expandedBatchIds,
    setExpandedBatchIds,
    clearingHistory,
    deletingRunId,
    historyError,
    feedEntries,
    batchIdsInFeed,
    feedContainerRef,
    topSentinelRef,
    feedBottomRef,
    toggleRunExpanded,
    toggleBatchExpanded,
    loadOlderRuns,
    handleFeedScroll,
    appendCompletedRun,
    handleSelectBatchRun,
    handleRetrySide,
    handleClearHistory,
    handleDeleteRun,
  };
}
