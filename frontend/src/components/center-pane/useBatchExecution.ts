import { useEffect, useRef, useState } from "react";
import type { ArenaRunRead, ArenaStreamRequest } from "../../api/types";
import type {
  BatchPacingSeconds,
  BatchQueueItem,
  BatchRunnerStatus,
} from "./BatchRunnerPanel";
import type { ArenaStreamOutcome } from "./useArenaStream";

interface UseBatchExecutionOptions {
  selectedDocumentId: string | null;
  hasReadyIndex: boolean;
  isConfigValid: boolean;
  streaming: boolean;
  buildArenaRequest: (trimmedQuery: string) => ArenaStreamRequest | null;
  startStream: (
    payload: ArenaStreamRequest,
    callbacks: { onComplete: (run: ArenaRunRead) => void }
  ) => Promise<ArenaStreamOutcome>;
  abortStream: () => void;
  onRunCompleted: (run: ArenaRunRead) => void;
  onCloseBatchDrawer: () => void;
}

export function useBatchExecution({
  selectedDocumentId,
  hasReadyIndex,
  isConfigValid,
  streaming,
  buildArenaRequest,
  startStream,
  abortStream,
  onRunCompleted,
  onCloseBatchDrawer,
}: UseBatchExecutionOptions) {
  const [batchItems, setBatchItems] = useState<BatchQueueItem[]>([]);
  const [batchStatus, setBatchStatus] = useState<BatchRunnerStatus>("idle");
  const [batchCurrentIndex, setBatchCurrentIndex] = useState(0);
  const [batchPacing, setBatchPacing] = useState<BatchPacingSeconds>(3);
  const [batchCountdown, setBatchCountdown] = useState<number | null>(null);
  const [batchPauseReason, setBatchPauseReason] = useState<string | null>(null);
  const [scorecardVisible, setScorecardVisible] = useState(false);

  const batchItemsRef = useRef<BatchQueueItem[]>(batchItems);
  batchItemsRef.current = batchItems;
  const batchPacingRef = useRef<BatchPacingSeconds>(batchPacing);
  batchPacingRef.current = batchPacing;
  const batchRunTokenRef = useRef(0);
  const batchStopRef = useRef(false);
  const batchPauseRef = useRef(false);
  const batchSkipRef = useRef(false);
  const batchWakeupRef = useRef<(() => void) | null>(null);
  const onCloseBatchDrawerRef = useRef(onCloseBatchDrawer);
  onCloseBatchDrawerRef.current = onCloseBatchDrawer;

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
    onCloseBatchDrawerRef.current();
  }, [selectedDocumentId]);

  useEffect(() => {
    return () => {
      batchRunTokenRef.current += 1;
      batchStopRef.current = true;
      batchWakeupRef.current?.();
      batchWakeupRef.current = null;
    };
  }, []);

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

      const outcome = await startStream(req, { onComplete: onRunCompleted });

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
          prev.map((it, i) => (i === doneIdx ? { ...it, status: "done", run: outcome.run } : it))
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
      onCloseBatchDrawerRef.current();
    }
  }

  function handleStartBatch() {
    if (!selectedDocumentId || !isConfigValid || !hasReadyIndex) {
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

  function replaceBatchItems(next: BatchQueueItem[]) {
    setBatchItems(next);
    if (batchStatus === "completed") {
      setBatchStatus("idle");
    }
  }

  function loadItems(nextItems: BatchQueueItem[]) {
    setBatchItems(nextItems);
    setBatchStatus("idle");
    setBatchCurrentIndex(0);
    setBatchPauseReason(null);
  }

  const isBatchBusy = batchStatus === "running" || batchStatus === "paused";
  const batchBadge = isBatchBusy
    ? `${Math.min(batchCurrentIndex + 1, batchItems.length)}/${batchItems.length}`
    : batchItems.length > 0
      ? String(batchItems.length)
      : null;
  const completedBatchItems = batchItems.filter(
    (item) => item.status === "done" && item.run !== undefined
  );

  return {
    batchItems,
    batchStatus,
    batchCurrentIndex,
    batchPacing,
    setBatchPacing,
    batchCountdown,
    batchPauseReason,
    scorecardVisible,
    setScorecardVisible,
    isBatchBusy,
    batchBadge,
    completedBatchItems,
    replaceBatchItems,
    loadItems,
    handleStartBatch,
    handlePauseBatch,
    handleResumeBatch,
    handleSkipCurrentBatchItem,
    handleStopBatch,
  };
}
