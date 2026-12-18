import { Columns2, Loader2, RefreshCw, Send, Sparkles, Square, X } from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type FormEvent,
  type KeyboardEvent,
  type SetStateAction,
  type UIEvent,
} from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ActiveCitationPreview,
  ArenaMode,
  ArenaRunRead,
  ArenaSide,
  ArenaStreamRequest,
  BenchmarkReportDetail,
  DocumentSummary,
  ModelCatalogItem,
  QuestionCategory,
  SessionRole,
  SidePipelineConfig,
  SuggestQuestionsResponse,
} from "../../api/types";
import { createSideConfig } from "../../utils/pipelineConfig";
import { ConfirmModal } from "../ui/ConfirmModal";
import { ArenaControls } from "./ArenaControls";
import { ArenaRunCard, type RetryModelOverride } from "./ArenaRunCard";
import {
  BatchRunnerPanel,
  type BatchPacingSeconds,
  type BatchQueueItem,
  type BatchRunnerStatus,
} from "./BatchRunnerPanel";
import { BatchScorecard } from "./BatchScorecard";
import { resolveModelDisplay } from "./ModelSelect";
import { PipelineConfigDrawer } from "./PipelineConfigDrawer";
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

function formatQuestionCategory(category: QuestionCategory): {
  label: string;
  classes: string;
} {
  switch (category) {
    case "fact_lookup":
      return {
        label: "Fact",
        classes: "border-cyan-500/35 bg-cyan-500/15 text-cyan-200",
      };
    case "multi_chunk_synthesis":
      return {
        label: "Synthesis",
        classes: "border-indigo-500/35 bg-indigo-500/15 text-indigo-200",
      };
    case "tail_retrieval":
      return {
        label: "Tail",
        classes: "border-emerald-500/35 bg-emerald-500/15 text-emerald-200",
      };
    case "comparison":
      return {
        label: "Compare",
        classes: "border-violet-500/35 bg-violet-500/15 text-violet-200",
      };
    case "abstention_probe":
      return {
        label: "Abstention",
        classes: "border-amber-500/40 bg-amber-500/15 text-amber-200",
      };
  }
}

export type ArenaOpenDrawer = "none" | "config" | "batch";

type PendingArenaConfirm =
  | { kind: "clear_history"; filename: string; runCount: number }
  | { kind: "delete_run"; runId: string; queryPreview: string };

interface CenterArenaPaneProps {
  selectedDocument: DocumentSummary | null;
  selectedRunId?: string | null;
  authRole?: SessionRole;
  openDrawer: ArenaOpenDrawer;
  onOpenDrawerChange: Dispatch<SetStateAction<ArenaOpenDrawer>>;
  onSelectRun?: (runId: string | null) => void;
  onOpenTelemetry?: () => void;
  onRunsChange?: (
    runs: ArenaRunRead[],
    activeRun: ArenaRunRead | null,
    evaluating: boolean
  ) => void;
  onSelectCitation?: (preview: ActiveCitationPreview | null) => void;
  onOpenResultReport?: (idOrSlug: string) => void;
}

export function CenterArenaPane({
  selectedDocument,
  selectedRunId = null,
  authRole = "demo",
  openDrawer,
  onOpenDrawerChange: setOpenDrawer,
  onSelectRun,
  onOpenTelemetry,
  onRunsChange,
  onSelectCitation,
  onOpenResultReport,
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
  const [runEval, setRunEval] = useState(true);
  const [configA, setConfigA] = useState<SidePipelineConfig>(() => createSideConfig());
  const [configB, setConfigB] = useState<SidePipelineConfig>(() => createSideConfig());
  const [query, setQuery] = useState("");
  const [deletingRunId, setDeletingRunId] = useState<string | null>(null);
  const [pendingConfirm, setPendingConfirm] = useState<PendingArenaConfirm | null>(null);

  const configOpen = openDrawer === "config";
  const batchOpen = openDrawer === "batch";
  const [batchItems, setBatchItems] = useState<BatchQueueItem[]>([]);
  const [batchStatus, setBatchStatus] = useState<BatchRunnerStatus>("idle");
  const [batchCurrentIndex, setBatchCurrentIndex] = useState(0);
  const [batchPacing, setBatchPacing] = useState<BatchPacingSeconds>(3);
  const [batchCountdown, setBatchCountdown] = useState<number | null>(null);
  const [batchPauseReason, setBatchPauseReason] = useState<string | null>(null);
  const [scorecardVisible, setScorecardVisible] = useState(false);
  const [saveReportOpen, setSaveReportOpen] = useState(false);
  const [saveReportTitle, setSaveReportTitle] = useState("");
  const [saveReportSlug, setSaveReportSlug] = useState("");
  const [saveReportConclusions, setSaveReportConclusions] = useState("");
  const [saveReportIsPublic, setSaveReportIsPublic] = useState(false);
  const [saveReportSubmitting, setSaveReportSubmitting] = useState(false);
  const [saveReportError, setSaveReportError] = useState<string | null>(null);
  const [savedReportResult, setSavedReportResult] = useState<BenchmarkReportDetail | null>(null);

  const [suggestionsByDoc, setSuggestionsByDoc] = useState<
    Record<string, SuggestQuestionsResponse>
  >({});
  const [suggestionsOpen, setSuggestionsOpen] = useState(false);
  const [suggestLoading, setSuggestLoading] = useState(false);
  const [suggestError, setSuggestError] = useState<string | null>(null);

  const feedContainerRef = useRef<HTMLDivElement | null>(null);
  const topSentinelRef = useRef<HTMLDivElement | null>(null);
  const feedBottomRef = useRef<HTMLDivElement | null>(null);
  const composerInputRef = useRef<HTMLTextAreaElement | null>(null);
  const shouldScrollToBottomRef = useRef(false);
  const pendingScrollRestoreRef = useRef<{
    prevScrollHeight: number;
    prevScrollTop: number;
  } | null>(null);
  const loadingMoreRef = useRef(false);
  const activeDocIdRef = useRef<string | null>(null);
  const requestSeqRef = useRef(0);

  const batchItemsRef = useRef<BatchQueueItem[]>(batchItems);
  batchItemsRef.current = batchItems;
  const batchPacingRef = useRef<BatchPacingSeconds>(batchPacing);
  batchPacingRef.current = batchPacing;
  const batchRunTokenRef = useRef(0);
  const batchStopRef = useRef(false);
  const batchPauseRef = useRef(false);
  const batchSkipRef = useRef(false);
  const batchWakeupRef = useRef<(() => void) | null>(null);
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
    batchRunTokenRef.current += 1;
    batchStopRef.current = true;
    batchPauseRef.current = false;
    batchSkipRef.current = false;
    batchWakeupRef.current?.();
    batchWakeupRef.current = null;
    setBatchItems([]);
    setBatchStatus("idle");
    setBatchCurrentIndex(0);
    setBatchCountdown(null);
    setBatchPauseReason(null);
    setScorecardVisible(false);
    setOpenDrawer((prev) => (prev === "batch" ? "none" : prev));
    setSuggestionsOpen(false);
    setSuggestError(null);
  }, [selectedDocumentId]);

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

  const isConfigValid =
    Boolean(indexAId && modelA) &&
    (mode === "model_comparison"
      ? Boolean(modelB)
      : mode === "strategy_comparison"
        ? Boolean(indexBId) && indexAId !== indexBId
        : true);

  function buildArenaRequest(trimmedQuery: string): ArenaStreamRequest | null {
    if (!selectedDocument || !isConfigValid) {
      return null;
    }
    const effectiveIndexBId =
      mode === "model_comparison" ? null : mode === "ablation" ? indexAId : indexBId;
    const effectiveModelB = mode === "model_comparison" ? modelB : modelA;
    const effectiveConfigB = mode === "ablation" ? configB : configA;
    return {
      document_id: selectedDocument.id,
      mode,
      query: trimmedQuery,
      index_a_id: indexAId,
      index_b_id: effectiveIndexBId,
      model_a: modelA,
      model_b: effectiveModelB,
      top_k: configA.top_k,
      use_reranker: configA.use_reranker,
      rrf_k: configA.rrf_k,
      temperature: configA.temperature,
      run_eval: runEval,
      config_a: configA,
      config_b: effectiveConfigB,
      judge_model: judgeModel || null,
    };
  }

  async function submitQuery(overrideQuery?: string) {
    if (!selectedDocument || streaming) {
      return;
    }
    const trimmed = (overrideQuery ?? query).trim();
    const requestPayload = trimmed ? buildArenaRequest(trimmed) : null;
    if (!requestPayload) {
      return;
    }

    if (overrideQuery === undefined) {
      setQuery("");
    }
    await startStream(requestPayload, {
      onComplete: (completedRun) => {
        setRuns((prev) => [...prev, completedRun]);
        onSelectRun?.(completedRun.id);
        clearActiveRun();
      },
    });
  }

  async function fetchSuggestions(forceRefresh = false): Promise<SuggestQuestionsResponse | null> {
    if (!selectedDocument) {
      return null;
    }
    const docId = selectedDocument.id;
    const existing = suggestionsByDoc[docId];
    if (existing && !forceRefresh) {
      setSuggestionsOpen(true);
      setSuggestError(null);
      return existing;
    }
    setSuggestLoading(true);
    setSuggestError(null);
    try {
      const res = await apiClient.suggestQuestions(docId, { forceRefresh });
      if (activeDocIdRef.current !== docId) {
        return null;
      }
      setSuggestionsByDoc((prev) => ({ ...prev, [docId]: res }));
      setSuggestionsOpen(true);
      return res;
    } catch (err) {
      if (activeDocIdRef.current === docId) {
        setSuggestError(
          err instanceof ApiError ? err.detail : "Failed to generate suggested questions."
        );
      }
      return null;
    } finally {
      if (activeDocIdRef.current === docId) {
        setSuggestLoading(false);
      }
    }
  }

  async function handleLoadSuggestionsIntoBatch() {
    const res = await fetchSuggestions(false);
    if (!res || res.questions.length === 0) {
      return;
    }
    const nextItems: BatchQueueItem[] = res.questions.map((item, idx) => ({
      id: `${Date.now()}-${idx}`,
      query: item.question,
      expectedFacts: [],
      expectAbstention: item.category === "abstention_probe",
      status: "pending",
    }));
    setBatchItems(nextItems);
    setBatchStatus("idle");
    setBatchCurrentIndex(0);
    setBatchPauseReason(null);
    setOpenDrawer("batch");
  }

  function wakeBatchLoop() {
    const resolver = batchWakeupRef.current;
    batchWakeupRef.current = null;
    resolver?.();
  }

  function waitForBatchWakeup(token: number): Promise<void> {
    if (batchRunTokenRef.current !== token) {
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      batchWakeupRef.current = resolve;
    });
  }

  async function runPacingDelay(seconds: BatchPacingSeconds, token: number): Promise<void> {
    if (seconds <= 0) {
      return;
    }
    for (let rem = seconds; rem > 0; rem -= 1) {
      if (
        batchRunTokenRef.current !== token ||
        batchStopRef.current ||
        batchPauseRef.current ||
        batchSkipRef.current
      ) {
        break;
      }
      setBatchCountdown(rem);
      await new Promise<void>((resolve) => {
        const timer = window.setTimeout(() => {
          batchWakeupRef.current = null;
          resolve();
        }, 1000);
        batchWakeupRef.current = () => {
          window.clearTimeout(timer);
          batchWakeupRef.current = null;
          resolve();
        };
      });
    }
    setBatchCountdown(null);
  }

  async function executeBatchLoop(token: number, batchId: string) {
    let idx = 0;
    while (idx < batchItemsRef.current.length) {
      if (batchRunTokenRef.current !== token || batchStopRef.current) {
        break;
      }

      if (batchPauseRef.current) {
        setBatchStatus("paused");
        await waitForBatchWakeup(token);
        if (batchRunTokenRef.current !== token || batchStopRef.current) {
          break;
        }
        if (batchSkipRef.current) {
          batchSkipRef.current = false;
          const skipIdx = idx;
          setBatchItems((prev) =>
            prev.map((it, i) => (i === skipIdx ? { ...it, status: "skipped" } : it))
          );
          idx += 1;
          continue;
        }
        setBatchStatus("running");
      }

      const currentItem = batchItemsRef.current[idx];
      if (!currentItem) {
        break;
      }
      if (currentItem.status === "done" || currentItem.status === "skipped") {
        idx += 1;
        continue;
      }

      const baseReq = buildArenaRequest(currentItem.query);
      if (!baseReq) {
        setBatchPauseReason("Arena configuration is incomplete for this mode.");
        batchPauseRef.current = true;
        continue;
      }
      const req: ArenaStreamRequest = {
        ...baseReq,
        expect_abstention: Boolean(currentItem.expectAbstention),
        batch_id: batchId,
        batch_index: idx,
        batch_size: batchItemsRef.current.length,
      };

      batchSkipRef.current = false;
      setBatchCurrentIndex(idx);
      setBatchPauseReason(null);
      setBatchItems((prev) =>
        prev.map((it, i) => (i === idx ? { ...it, status: "running", error: undefined } : it))
      );

      const outcome = await startStream(req, {
        onComplete: (completedRun) => {
          setRuns((prev) => [...prev, completedRun]);
          onSelectRun?.(completedRun.id);
          clearActiveRun();
        },
      });

      if (batchRunTokenRef.current !== token) {
        return;
      }

      if (batchStopRef.current) {
        break;
      }

      if (batchSkipRef.current) {
        batchSkipRef.current = false;
        const skipIdx = idx;
        setBatchItems((prev) =>
          prev.map((it, i) => (i === skipIdx ? { ...it, status: "skipped" } : it))
        );
        idx += 1;
        continue;
      }

      if (outcome.status === "completed") {
        const doneIdx = idx;
        setBatchItems((prev) =>
          prev.map((it, i) =>
            i === doneIdx ? { ...it, status: "done", run: outcome.run } : it
          )
        );
        setScorecardVisible(true);
        idx += 1;
        if (idx < batchItemsRef.current.length && !batchStopRef.current && !batchPauseRef.current) {
          await runPacingDelay(batchPacingRef.current, token);
        }
        continue;
      }

      if (outcome.status === "aborted") {
        const pausedIdx = idx;
        setBatchItems((prev) =>
          prev.map((it, i) => (i === pausedIdx ? { ...it, status: "paused" } : it))
        );
        if (!batchPauseRef.current) {
          setBatchPauseReason("Query stream interrupted.");
          batchPauseRef.current = true;
        }
        continue;
      }

      // Global HTTP error (e.g. 429, budget cap, network) or global SSE error -> auto-pause cleanly
      const errIdx = idx;
      const errPrefix = outcome.httpStatus ? `HTTP ${outcome.httpStatus}: ` : "";
      setBatchPauseReason(`${errPrefix}${outcome.message}`);
      setBatchItems((prev) =>
        prev.map((it, i) =>
          i === errIdx ? { ...it, status: "paused", error: outcome.message } : it
        )
      );
      batchPauseRef.current = true;
    }

    if (batchRunTokenRef.current !== token) {
      return;
    }

    setBatchCountdown(null);
    if (batchStopRef.current) {
      setBatchItems((prev) =>
        prev.map((it) =>
          it.status === "running" || it.status === "paused" ? { ...it, status: "pending" } : it
        )
      );
      const anyDone = batchItemsRef.current.some((it) => it.status === "done");
      setBatchStatus(anyDone ? "completed" : "idle");
    } else {
      setBatchStatus("completed");
      setOpenDrawer((prev) => (prev === "batch" ? "none" : prev));
    }
  }

  function handleStartBatch() {
    if (!selectedDocument || !isConfigValid || readyIndexes.length === 0) {
      return;
    }
    if (batchStatus === "running" || batchStatus === "paused" || streaming) {
      return;
    }
    if (batchItems.length === 0) {
      return;
    }

    const resetItems: BatchQueueItem[] = batchItems.map((it) => ({
      ...it,
      status: "pending",
      run: undefined,
      error: undefined,
    }));
    batchItemsRef.current = resetItems;
    setBatchItems(resetItems);
    setBatchCurrentIndex(0);
    setBatchPauseReason(null);
    setBatchCountdown(null);
    setScorecardVisible(false);
    setBatchStatus("running");

    batchStopRef.current = false;
    batchPauseRef.current = false;
    batchSkipRef.current = false;
    const token = ++batchRunTokenRef.current;
    const batchId = `batch-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
    void executeBatchLoop(token, batchId);
  }

  function handlePauseBatch() {
    if (batchStatus !== "running") {
      return;
    }
    batchPauseRef.current = true;
    setBatchPauseReason("Paused by user.");
    setBatchStatus("paused");
    wakeBatchLoop();
    if (streaming) {
      abortStream();
    }
  }

  function handleResumeBatch() {
    if (batchStatus !== "paused") {
      return;
    }
    batchPauseRef.current = false;
    setBatchPauseReason(null);
    setBatchStatus("running");
    wakeBatchLoop();
  }

  function handleSkipCurrentBatchItem() {
    if (batchStatus !== "running" && batchStatus !== "paused") {
      return;
    }
    batchSkipRef.current = true;
    batchPauseRef.current = false;
    setBatchPauseReason(null);
    wakeBatchLoop();
    if (streaming) {
      abortStream();
    }
  }

  function handleStopBatch() {
    batchStopRef.current = true;
    batchPauseRef.current = false;
    batchSkipRef.current = false;
    setBatchPauseReason(null);
    setBatchCountdown(null);
    wakeBatchLoop();
    if (streaming) {
      abortStream();
    }
  }

  function handleSelectBatchRun(runId: string) {
    onSelectRun?.(runId);
    const card = window.document.querySelector(`[data-run-id="${runId}"]`);
    if (card instanceof HTMLElement) {
      card.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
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
        if (run.id !== runId) {
          return run;
        }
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
      {
        judgeModel: judgeModel || null,
        overrideModel: overrideModel ?? null,
        config: effectiveRetryConfig,
        temperature: effectiveRetryConfig.temperature,
        runEval,
      }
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

  const isBatchBusy = batchStatus === "running" || batchStatus === "paused";
  const activeSuggestions = selectedDocument
    ? suggestionsByDoc[selectedDocument.id] ?? null
    : null;
  const sideALabel =
    mode === "strategy_comparison"
      ? (readyIndexes.find((idx) => idx.id === indexAId)?.strategy.replace("_", "-") ?? "Side A")
      : resolveModelDisplay(modelA, models).label;
  const sideBLabel =
    mode === "strategy_comparison"
      ? (readyIndexes.find((idx) => idx.id === indexBId)?.strategy.replace("_", "-") ?? "Side B")
      : mode === "ablation"
        ? `${resolveModelDisplay(modelA, models).label} (B)`
        : resolveModelDisplay(modelB, models).label;
  const batchBadge =
    isBatchBusy
      ? `${Math.min(batchCurrentIndex + 1, batchItems.length)}/${batchItems.length}`
      : batchItems.length > 0
        ? String(batchItems.length)
        : null;
  const completedBatchItems = batchItems.filter(
    (item) => item.status === "done" && item.run !== undefined
  );

  function openSaveReportModal() {
    if (!selectedDocument || completedBatchItems.length === 0) {
      return;
    }
    setSaveReportTitle(`${selectedDocument.filename} — ${sideALabel} vs ${sideBLabel}`);
    setSaveReportSlug("");
    setSaveReportConclusions("");
    setSaveReportIsPublic(false);
    setSaveReportError(null);
    setSavedReportResult(null);
    setSaveReportOpen(true);
  }

  async function handleSubmitSaveReport(event: FormEvent) {
    event.preventDefault();
    if (!selectedDocument || completedBatchItems.length === 0) {
      return;
    }
    setSaveReportSubmitting(true);
    setSaveReportError(null);
    try {
      const created = await apiClient.createResult({
        title: saveReportTitle.trim(),
        slug: saveReportSlug.trim() || null,
        document_filename: selectedDocument.filename,
        is_public: authRole === "admin" ? saveReportIsPublic : false,
        conclusions_md: saveReportConclusions,
        side_a_label: sideALabel,
        side_b_label: sideBLabel,
        arena_run_ids: completedBatchItems.map((item) => item.run!.id),
        run_tags: completedBatchItems.map((item) => ({
          run_id: item.run!.id,
          expect_abstention: Boolean(item.expectAbstention),
          expected_facts: item.expectedFacts,
          category: item.expectAbstention ? "abstention_probe" : undefined,
        })),
        experiment_meta: {
          mode,
          model_a: modelA,
          model_b: mode === "model_comparison" ? modelB : modelA,
          judge_model: runEval ? judgeModel : null,
          source: "batch_runner",
        },
      });
      setSavedReportResult(created);
    } catch (err) {
      setSaveReportError(
        err instanceof Error ? err.message : "Failed to save benchmark report."
      );
    } finally {
      setSaveReportSubmitting(false);
    }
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
        configA={configA}
        configB={configB}
        disabled={streaming || isBatchBusy}
        runCount={runs.length}
        clearingHistory={clearingHistory}
        configOpen={configOpen}
        onConfigOpenChange={(open) =>
          setOpenDrawer((prev) => (open ? "config" : prev === "config" ? "none" : prev))
        }
        batchOpen={batchOpen}
        batchBadge={batchBadge}
        onToggleBatch={() => setOpenDrawer((prev) => (prev === "batch" ? "none" : "batch"))}
        onClearHistory={() => {
          if (!selectedDocument || runs.length === 0) {
            return;
          }
          setPendingConfirm({
            kind: "clear_history",
            filename: selectedDocument.filename,
            runCount: runs.length,
          });
        }}
      />

      <div className="relative flex min-h-0 flex-1 flex-col">
        {openDrawer !== "none" && (
          <>
            <div
              aria-hidden="true"
              onClick={() => setOpenDrawer("none")}
              className="absolute inset-0 z-20 bg-slate-950/60 backdrop-blur-[2px]"
            />
            <div className="pointer-events-none absolute inset-0 z-[25] flex flex-col px-4 py-2.5 lg:px-6">
              <div className="pointer-events-auto mx-auto flex min-h-0 w-full max-w-7xl flex-1 flex-col">
                {configOpen && (
                  <PipelineConfigDrawer
                    mode={mode}
                    onModeChange={handleModeChange}
                    configA={configA}
                    configB={configB}
                    onChangeA={(next) => {
                      setConfigA(next);
                      if (mode !== "ablation") {
                        setConfigB({ ...next });
                      }
                    }}
                    onChangeB={(next) => {
                      if (mode === "ablation") {
                        setConfigB(next);
                      } else {
                        setConfigA({ ...next });
                        setConfigB(next);
                      }
                    }}
                    readyIndexes={readyIndexes}
                    indexAId={indexAId}
                    indexBId={indexBId}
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
                    }}
                    models={models}
                    modelA={modelA}
                    modelB={modelB}
                    judgeModel={judgeModel}
                    runEval={runEval}
                    onModelAChange={(id) => {
                      setModelA(id);
                      if (mode !== "model_comparison") {
                        setModelB(id);
                      }
                    }}
                    onModelBChange={(id) => {
                      if (mode === "model_comparison") {
                        setModelB(id);
                      } else {
                        setModelA(id);
                        setModelB(id);
                      }
                    }}
                    onJudgeModelChange={setJudgeModel}
                    onRunEvalChange={setRunEval}
                    disabled={streaming || isBatchBusy}
                    onClose={() => setOpenDrawer("none")}
                  />
                )}
                {batchOpen && (
                  <BatchRunnerPanel
                    documentFilename={selectedDocument.filename}
                    items={batchItems}
                    batchStatus={batchStatus}
                    currentIndex={batchCurrentIndex}
                    pacingSeconds={batchPacing}
                    countdownSeconds={batchCountdown}
                    runEval={runEval}
                    pauseReason={batchPauseReason}
                    isConfigValid={isConfigValid}
                    hasReadyIndex={readyIndexes.length > 0}
                    suggestLoading={suggestLoading}
                    onReplaceItems={(next) => {
                      setBatchItems(next);
                      if (batchStatus === "completed") {
                        setBatchStatus("idle");
                      }
                    }}
                    onPacingChange={setBatchPacing}
                    onRunEvalChange={setRunEval}
                    onUseSuggestions={() => void handleLoadSuggestionsIntoBatch()}
                    onStartBatch={handleStartBatch}
                    onPauseBatch={handlePauseBatch}
                    onResumeBatch={handleResumeBatch}
                    onSkipCurrent={handleSkipCurrentBatchItem}
                    onStopBatch={handleStopBatch}
                    onOpenSaveReport={openSaveReportModal}
                    onClose={() => setOpenDrawer((prev) => (prev === "batch" ? "none" : prev))}
                  />
                )}
              </div>
            </div>
          </>
        )}

        <div
          ref={feedContainerRef}
          onScroll={handleFeedScroll}
          className="min-h-0 flex-1 overflow-y-auto px-5 py-3.5 lg:px-6"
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

        {scorecardVisible && (
          <BatchScorecard
            documentFilename={selectedDocument.filename}
            mode={mode}
            sideALabel={sideALabel}
            sideBLabel={sideBLabel}
            items={batchItems}
            batchStatus={batchStatus}
            selectedRunId={selectedRunId}
            onSelectRun={handleSelectBatchRun}
            onOpenSaveReport={openSaveReportModal}
            onDismiss={() => setScorecardVisible(false)}
          />
        )}

        {loadingRuns && runs.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
            <span>Loading Arena run history...</span>
          </div>
        ) : runs.length === 0 && !activeRun ? (
          <div className="flex min-h-[220px] flex-1 flex-col items-center justify-center text-center">
            <div className="max-w-md space-y-3 rounded-2xl border border-dashed border-slate-800/90 bg-slate-900/25 p-6">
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
              {readyIndexes.length > 0 && (
                <div className="pt-1">
                  <button
                    type="button"
                    disabled={suggestLoading}
                    onClick={() => void fetchSuggestions(false)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/40 bg-cyan-500/15 px-3.5 py-2 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/25 disabled:opacity-50"
                  >
                    {suggestLoading ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5" />
                    )}
                    <span>{suggestLoading ? "Generating..." : "Suggest Questions"}</span>
                  </button>
                </div>
              )}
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
              <div key={run.id} data-run-id={run.id}>
                <ArenaRunCard
                  run={run}
                  documentFilename={selectedDocument.filename}
                  models={models}
                  streaming={false}
                  evaluating={retryingTarget?.runId === run.id && evaluating}
                  selected={selectedRunId === run.id}
                  retryingSide={retryingTarget?.runId === run.id ? retryingTarget.side : null}
                  retryDisabled={streaming || isBatchBusy}
                  rerunDisabled={streaming || evaluating || isBatchBusy || !isConfigValid}
                  deleting={deletingRunId === run.id}
                  deleteDisabled={streaming || evaluating || isBatchBusy || deletingRunId !== null}
                  fallbackModelA={getFallbackRetryModel(run.model_a, run.metrics_a.error, modelA)}
                  fallbackModelB={getFallbackRetryModel(run.model_b, run.metrics_b.error, modelB)}
                  onSelectRun={() => onSelectRun?.(run.id)}
                  onOpenTelemetry={onOpenTelemetry}
                  onRerun={() => void submitQuery(run.query)}
                  onDelete={() => {
                    const trimmed = run.query.trim();
                    const preview =
                      trimmed.length > 120 ? `${trimmed.slice(0, 117).trimEnd()}...` : trimmed;
                    setPendingConfirm({
                      kind: "delete_run",
                      runId: run.id,
                      queryPreview: preview,
                    });
                  }}
                  onRetrySide={handleRetrySide}
                  onSelectCitation={onSelectCitation}
                />
              </div>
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
        <div className="mx-auto w-full max-w-7xl space-y-2">
          {suggestError && (
            <div
              role="alert"
              className="flex items-center justify-between gap-2 rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-1.5 text-xs text-rose-200"
            >
              <span>{suggestError}</span>
              <button
                type="button"
                onClick={() => setSuggestError(null)}
                className="text-rose-300 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {suggestionsOpen && activeSuggestions && activeSuggestions.questions.length > 0 && (
            <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/75 p-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                  <Sparkles className="h-3.5 w-3.5 text-cyan-400" />
                  <span>Suggested Questions</span>
                  <span className="font-mono text-[10px] font-normal lowercase text-slate-500">
                    {activeSuggestions.cached ? "cached" : activeSuggestions.model}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={isBatchBusy}
                    onClick={() => void handleLoadSuggestionsIntoBatch()}
                    className="rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-200 transition hover:bg-indigo-500/25 disabled:opacity-50"
                  >
                    Load into Batch
                  </button>
                  <button
                    type="button"
                    disabled={suggestLoading}
                    onClick={() => void fetchSuggestions(true)}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-300 transition hover:border-slate-600 hover:text-white disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3 w-3 ${suggestLoading ? "animate-spin" : ""}`} />
                    <span>Refresh</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setSuggestionsOpen(false)}
                    aria-label="Hide suggested questions"
                    className="rounded p-0.5 text-slate-400 hover:bg-slate-800 hover:text-white"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {activeSuggestions.questions.map((item) => {
                  const badge = formatQuestionCategory(item.category);
                  return (
                    <button
                      key={`${item.category}-${item.question}`}
                      type="button"
                      title={item.rationale || item.question}
                      onClick={() => {
                        setQuery(item.question);
                        composerInputRef.current?.focus();
                      }}
                      className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1 text-left text-xs text-slate-200 transition hover:border-cyan-500/45 hover:bg-slate-900"
                    >
                      <span
                        className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${badge.classes}`}
                      >
                        {badge.label}
                      </span>
                      <span className="truncate">{item.question}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {readyIndexes.length > 0 && (
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                disabled={suggestLoading}
                onClick={() => {
                  if (suggestionsOpen && activeSuggestions) {
                    setSuggestionsOpen(false);
                  } else {
                    void fetchSuggestions(false);
                  }
                }}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/80 px-2.5 py-0.5 text-[11px] font-medium text-slate-300 transition hover:border-cyan-500/45 hover:text-cyan-200 disabled:opacity-50"
              >
                {suggestLoading ? (
                  <Loader2 className="h-3 w-3 animate-spin text-cyan-400" />
                ) : (
                  <Sparkles className="h-3 w-3 text-cyan-400" />
                )}
                <span>
                  {suggestLoading
                    ? "Suggesting..."
                    : suggestionsOpen && activeSuggestions
                      ? "Hide Suggestions"
                      : activeSuggestions
                        ? `Suggest Questions (${activeSuggestions.questions.length})`
                        : "Suggest Questions"}
                </span>
              </button>
              {!runEval && (
                <span className="font-mono text-[11px] text-slate-500">
                  AI Judge: Off (latency-only)
                </span>
              )}
            </div>
          )}

          <div className="flex items-stretch gap-2">
            <textarea
              ref={composerInputRef}
              rows={2}
              value={query}
              disabled={streaming || isBatchBusy || readyIndexes.length === 0}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={
                isBatchBusy
                  ? "Batch running — use Batch controls above to pause or stop..."
                  : readyIndexes.length > 0
                    ? `Ask ${selectedDocument.filename} (Enter to compare)...`
                    : "Index a strategy first to enable Arena queries..."
              }
              className="min-h-[54px] max-h-36 flex-1 resize-none rounded-xl border border-slate-800 bg-slate-900 px-3.5 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none disabled:opacity-50"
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
                disabled={!canSend || isBatchBusy}
                className="inline-flex shrink-0 self-stretch items-center gap-1.5 rounded-xl border border-transparent bg-cyan-500 px-4 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:border-slate-800 disabled:bg-slate-800/90 disabled:text-slate-500 disabled:hover:bg-slate-800/90"
              >
                <Send className="h-3.5 w-3.5" />
                <span>Compare</span>
              </button>
            )}
          </div>
        </div>
      </form>
      </div>

      <ConfirmModal
        open={pendingConfirm !== null}
        title={
          pendingConfirm?.kind === "clear_history"
            ? "Clear Arena history?"
            : "Remove Arena run?"
        }
        description={
          pendingConfirm?.kind === "clear_history"
            ? `This permanently deletes all ${pendingConfirm.runCount} Arena comparison ${
                pendingConfirm.runCount === 1 ? "run" : "runs"
              } for this document. This action cannot be undone.`
            : "This permanently deletes this comparison card and its evaluation scores from Arena history."
        }
        detail={
          pendingConfirm?.kind === "clear_history"
            ? pendingConfirm.filename
            : pendingConfirm?.kind === "delete_run"
              ? pendingConfirm.queryPreview
              : undefined
        }
        confirmLabel={
          pendingConfirm?.kind === "clear_history" ? "Clear History" : "Remove Card"
        }
        confirming={clearingHistory || deletingRunId !== null}
        onCancel={() => setPendingConfirm(null)}
        onConfirm={async () => {
          if (!pendingConfirm) {
            return;
          }
          if (pendingConfirm.kind === "clear_history") {
            await handleClearHistory();
          } else {
            await handleDeleteRun(pendingConfirm.runId);
          }
          setPendingConfirm(null);
        }}
      />

      {saveReportOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="save-report-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
        >
          <div className="w-full max-w-lg rounded-2xl border border-slate-800 bg-slate-900 p-5 shadow-2xl">
            <div className="mb-4 flex items-center justify-between gap-2">
              <div>
                <h2 id="save-report-modal-title" className="text-sm font-bold text-slate-100">
                  Save / Publish Benchmark Report
                </h2>
                <p className="text-xs text-slate-400">
                  Persist {completedBatchItems.length} completed batch{" "}
                  {completedBatchItems.length === 1 ? "run" : "runs"} as a self-contained snapshot
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSaveReportOpen(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
                aria-label="Close save report modal"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {savedReportResult ? (
              <div className="space-y-4">
                <div className="rounded-xl border border-emerald-500/35 bg-emerald-950/25 p-3.5 text-xs text-emerald-100">
                  <div className="font-semibold">Report saved successfully</div>
                  <p className="mt-1 font-mono text-[11px] text-emerald-200/90">
                    /results/{savedReportResult.slug ?? savedReportResult.id}
                  </p>
                </div>
                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setSaveReportOpen(false)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 hover:text-white"
                  >
                    Close
                  </button>
                  {onOpenResultReport && (
                    <button
                      type="button"
                      onClick={() => {
                        const target = savedReportResult.slug ?? savedReportResult.id;
                        setSaveReportOpen(false);
                        onOpenResultReport(target);
                      }}
                      className="rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400"
                    >
                      Open Report →
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <form onSubmit={(e) => void handleSubmitSaveReport(e)} className="space-y-3">
                {saveReportError && (
                  <div className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-2 text-xs text-rose-200">
                    {saveReportError}
                  </div>
                )}

                <label className="block space-y-1 text-xs">
                  <span className="font-medium text-slate-300">Report Title</span>
                  <input
                    type="text"
                    required
                    maxLength={200}
                    value={saveReportTitle}
                    onChange={(e) => setSaveReportTitle(e.target.value)}
                    className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                  />
                </label>

                <label className="block space-y-1 text-xs">
                  <span className="font-medium text-slate-300">
                    Custom URL Slug <span className="text-slate-500">(optional)</span>
                  </span>
                  <input
                    type="text"
                    maxLength={80}
                    placeholder="auto-generated-from-title"
                    value={saveReportSlug}
                    onChange={(e) => setSaveReportSlug(e.target.value)}
                    className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                  />
                </label>

                <label className="block space-y-1 text-xs">
                  <span className="font-medium text-slate-300">
                    Conclusions (Markdown, optional)
                  </span>
                  <textarea
                    rows={4}
                    value={saveReportConclusions}
                    onChange={(e) => setSaveReportConclusions(e.target.value)}
                    placeholder="Summarize key findings, tradeoffs, and failure modes..."
                    className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                  />
                </label>

                {authRole === "admin" ? (
                  <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                    <input
                      type="checkbox"
                      checked={saveReportIsPublic}
                      onChange={(e) => setSaveReportIsPublic(e.target.checked)}
                      className="rounded border-slate-700 bg-slate-950 text-cyan-500"
                    />
                    <span>Publish publicly (visible on /results without login)</span>
                  </label>
                ) : (
                  <p className="text-[11px] text-slate-400">
                    Demo sessions save reports privately to the active session.
                  </p>
                )}

                <div className="flex items-center justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setSaveReportOpen(false)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 hover:text-white"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={saveReportSubmitting || !saveReportTitle.trim()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
                  >
                    {saveReportSubmitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    <span>Save Report</span>
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
