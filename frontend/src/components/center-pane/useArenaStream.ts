import { useCallback, useRef, useState } from "react";
import { loadStoredAuth, triggerUnauthorized } from "../../api/client";
import type {
  ArenaEvalResult,
  ArenaRetrySideRequest,
  ArenaRunRead,
  ArenaSide,
  ArenaStreamRequest,
  RetrievalSnapshot,
  SideMetrics,
  SidePipelineConfig,
} from "../../api/types";
import { resolveSideInstructions } from "../../utils/docInstructions";

interface RunStartedPayload {
  run_id: string;
  mode: ArenaRunRead["mode"];
  created_at: string;
}

interface RetrievalEventPayload extends RetrievalSnapshot {
  side: "shared" | ArenaSide;
}

interface DeltaEventPayload {
  side: ArenaSide;
  text: string;
}

interface ErrorEventPayload {
  side: ArenaSide | "global";
  message: string;
}

interface DoneEventPayload {
  run_id: string;
  langfuse_trace_id?: string | null;
  langfuse_trace_url?: string | null;
}

export type ArenaStreamOutcome =
  | { status: "completed"; run: ArenaRunRead }
  | { status: "aborted" }
  | {
      status: "error";
      message: string;
      httpStatus?: number;
      isGlobalSseError?: boolean;
    };

class SseHttpError extends Error {
  readonly status: number;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "SseHttpError";
    this.status = status;
  }
}

export interface RetryTarget {
  runId: string;
  side: ArenaSide;
}

export interface RetryOptions {
  judgeModel?: string | null;
  overrideModel?: string | null;
  config?: SidePipelineConfig | null;
  temperature?: number | null;
  runEval?: boolean;
}

export interface RetryCallbacks {
  onDelta: (text: string) => void;
  onMetrics: (metrics: SideMetrics) => void;
  onEvalResult?: (evalResult: ArenaEvalResult) => void;
  onError: (message: string) => void;
  onDone?: () => void;
}

function emptyTelemetry() {
  return {
    embed_ms: 0,
    db_search_ms: 0,
    rerank_ms: 0,
    total_ms: 0,
    dense_candidates: 0,
    sparse_candidates: 0,
    fused_candidates: 0,
    hydrated_candidates: 0,
    reranker_enabled: false,
    strategy: "",
  };
}

function emptyMetrics(side: ArenaSide, model: string): SideMetrics {
  return {
    side,
    model,
    ttft_ms: null,
    total_ms: 0,
    input_tokens: 0,
    output_tokens: 0,
    cost_usd: 0,
    error: null,
  };
}

function parseSseBlock(block: string): { event: string; data: string } | null {
  const lines = block.split(/\r?\n/);
  let event = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (dataLines.length === 0) {
    return null;
  }
  return { event, data: dataLines.join("\n") };
}

async function consumeSsePost(
  path: string,
  body: object,
  token: string,
  signal: AbortSignal,
  onEvent: (eventName: string, rawJson: string) => void
): Promise<void> {
  const response = await fetch(path, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok) {
    if (response.status === 401) {
      triggerUnauthorized();
    }
    let detail = `Arena request failed (HTTP ${response.status})`;
    try {
      const errJson = (await response.json()) as { detail?: unknown };
      if (typeof errJson.detail === "string") {
        detail = errJson.detail;
      }
    } catch {
      // ignore non-JSON body
    }
    throw new SseHttpError(response.status, detail);
  }

  if (!response.body) {
    throw new Error("Streaming response body is unavailable in this browser.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });

    const blocks = buffer.split(/\r?\n\r?\n/);
    buffer = blocks.pop() ?? "";

    for (const block of blocks) {
      const frame = parseSseBlock(block);
      if (frame) {
        onEvent(frame.event, frame.data);
      }
    }
  }

  if (buffer.trim()) {
    const tail = parseSseBlock(buffer);
    if (tail) {
      onEvent(tail.event, tail.data);
    }
  }
}

export function useArenaStream() {
  const [streaming, setStreaming] = useState(false);
  const [evaluating, setEvaluating] = useState(false);
  const [retryingTarget, setRetryingTarget] = useState<RetryTarget | null>(null);
  const [activeRun, setActiveRun] = useState<ArenaRunRead | null>(null);
  const [streamError, setStreamError] = useState<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  const abortStream = useCallback(() => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setStreaming(false);
    setEvaluating(false);
    setRetryingTarget(null);
  }, []);

  const startStream = useCallback(
    async (
      request: ArenaStreamRequest,
      options?: { onComplete?: (finalRun: ArenaRunRead) => void }
    ): Promise<ArenaStreamOutcome> => {
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      const auth = loadStoredAuth();
      if (!auth) {
        triggerUnauthorized();
        return { status: "error", message: "Unauthorized", httpStatus: 401 };
      }

      setStreaming(true);
      setEvaluating(false);
      setRetryingTarget(null);
      setStreamError(null);

      let workingRun: ArenaRunRead = {
        id: `pending-${Date.now()}`,
        document_id: request.document_id,
        mode: request.mode,
        query: request.query,
        index_a_id: request.index_a_id,
        index_b_id: request.mode === "model_comparison" ? null : (request.index_b_id ?? null),
        model_a: request.model_a,
        model_b: request.model_b ?? request.model_a,
        retrieval_a: { chunks: [], near_miss_chunks: [], telemetry: emptyTelemetry() },
        retrieval_b: null,
        response_a: "",
        response_b: "",
        metrics_a: emptyMetrics("a", request.model_a),
        metrics_b: emptyMetrics("b", request.model_b ?? request.model_a),
        eval_result: null,
        config_a: request.config_a
          ? {
              ...request.config_a,
              custom_instructions: resolveSideInstructions(
                request.config_a,
                request.custom_instructions
              ),
            }
          : null,
        config_b: request.config_b
          ? {
              ...request.config_b,
              custom_instructions: resolveSideInstructions(
                request.config_b,
                request.custom_instructions
              ),
            }
          : null,
        batch_id: request.batch_id ?? null,
        batch_index: request.batch_index ?? null,
        batch_size: request.batch_size ?? null,
        created_at: new Date().toISOString(),
      };
      let globalSseError: string | null = null;
      let streamCompleted = false;
      setActiveRun(workingRun);

      try {
        await consumeSsePost(
          "/api/v1/arena/stream",
          request,
          auth.token,
          controller.signal,
          (eventName, rawJson) => {
            const parsed = JSON.parse(rawJson) as unknown;

            switch (eventName) {
              case "run_started": {
                const p = parsed as RunStartedPayload;
                workingRun = {
                  ...workingRun,
                  id: p.run_id,
                  created_at: p.created_at,
                };
                setActiveRun(workingRun);
                break;
              }
              case "retrieval": {
                const p = parsed as RetrievalEventPayload;
                const snapshot: RetrievalSnapshot = {
                  chunks: p.chunks,
                  near_miss_chunks: p.near_miss_chunks ?? [],
                  telemetry: p.telemetry,
                };
                workingRun =
                  p.side === "b"
                    ? { ...workingRun, retrieval_b: snapshot }
                    : { ...workingRun, retrieval_a: snapshot };
                setActiveRun(workingRun);
                break;
              }
              case "delta": {
                const p = parsed as DeltaEventPayload;
                workingRun =
                  p.side === "a"
                    ? { ...workingRun, response_a: workingRun.response_a + p.text }
                    : { ...workingRun, response_b: workingRun.response_b + p.text };
                setActiveRun(workingRun);
                break;
              }
              case "metrics": {
                const p = parsed as SideMetrics;
                workingRun =
                  p.side === "a"
                    ? { ...workingRun, metrics_a: p }
                    : { ...workingRun, metrics_b: p };
                setActiveRun(workingRun);
                break;
              }
              case "error": {
                const p = parsed as ErrorEventPayload;
                if (p.side === "global") {
                  globalSseError = p.message;
                  setStreamError(p.message);
                } else if (p.side === "a") {
                  workingRun = {
                    ...workingRun,
                    metrics_a: { ...workingRun.metrics_a, error: p.message },
                  };
                  setActiveRun(workingRun);
                } else {
                  workingRun = {
                    ...workingRun,
                    metrics_b: { ...workingRun.metrics_b, error: p.message },
                  };
                  setActiveRun(workingRun);
                }
                break;
              }
              case "streams_done": {
                setEvaluating(true);
                break;
              }
              case "eval_result": {
                setEvaluating(false);
                workingRun = {
                  ...workingRun,
                  eval_result: parsed as ArenaEvalResult,
                };
                setActiveRun(workingRun);
                break;
              }
              case "done": {
                const p = parsed as DoneEventPayload;
                if (p.langfuse_trace_id) {
                  workingRun = {
                    ...workingRun,
                    langfuse_trace_id: p.langfuse_trace_id,
                    langfuse_trace_url: p.langfuse_trace_url ?? null,
                  };
                  setActiveRun(workingRun);
                }
                streamCompleted = true;
                setEvaluating(false);
                if (globalSseError === null) {
                  options?.onComplete?.(workingRun);
                }
                break;
              }
              default:
                break;
            }
          }
        );
        if (globalSseError !== null) {
          setActiveRun(null);
          return {
            status: "error",
            message: globalSseError,
            isGlobalSseError: true,
          };
        }
        if (!streamCompleted) {
          return { status: "error", message: "Arena stream closed before completion." };
        }
        return { status: "completed", run: workingRun };
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return { status: "aborted" };
        }
        const message = err instanceof Error ? err.message : "Unexpected Arena streaming error.";
        setStreamError(message);
        setActiveRun(null);
        return {
          status: "error",
          message,
          httpStatus: err instanceof SseHttpError ? err.status : undefined,
        };
      } finally {
        if (abortControllerRef.current === controller) {
          abortControllerRef.current = null;
          setStreaming(false);
          setEvaluating(false);
        }
      }
    },
    []
  );

  const retrySide = useCallback(
    async (
      runId: string,
      side: ArenaSide,
      callbacks: RetryCallbacks,
      options?: RetryOptions
    ) => {
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      const auth = loadStoredAuth();
      if (!auth) {
        triggerUnauthorized();
        return;
      }

      const judgeModel = options?.judgeModel;
      const overrideModel = options?.overrideModel;
      const config = options?.config;
      const temperature = options?.temperature;
      const runEval = options?.runEval;

      setStreaming(true);
      setRetryingTarget({ runId, side });
      setStreamError(null);

      const retryPayload: ArenaRetrySideRequest = {
        side,
        ...(judgeModel ? { judge_model: judgeModel } : {}),
        ...(overrideModel ? { model: overrideModel } : {}),
        ...(config ? { config } : {}),
        ...(temperature !== null && temperature !== undefined ? { temperature } : {}),
        ...(runEval !== undefined ? { run_eval: runEval } : {}),
      };

      try {
        await consumeSsePost(
          `/api/v1/arena/runs/${encodeURIComponent(runId)}/retry-side`,
          retryPayload,
          auth.token,
          controller.signal,
          (eventName, rawJson) => {
            const parsed = JSON.parse(rawJson) as unknown;
            switch (eventName) {
              case "delta": {
                const p = parsed as DeltaEventPayload;
                callbacks.onDelta(p.text);
                break;
              }
              case "metrics": {
                callbacks.onMetrics(parsed as SideMetrics);
                if (runEval !== false) {
                  setEvaluating(true);
                }
                break;
              }
              case "eval_result": {
                setEvaluating(false);
                callbacks.onEvalResult?.(parsed as ArenaEvalResult);
                break;
              }
              case "error": {
                const p = parsed as ErrorEventPayload;
                callbacks.onError(p.message);
                break;
              }
              case "done": {
                setEvaluating(false);
                callbacks.onDone?.();
                break;
              }
              default:
                break;
            }
          }
        );
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        const message = err instanceof Error ? err.message : "Retry request failed.";
        callbacks.onError(message);
      } finally {
        if (abortControllerRef.current === controller) {
          abortControllerRef.current = null;
          setStreaming(false);
          setEvaluating(false);
          setRetryingTarget(null);
        }
      }
    },
    []
  );

  const clearActiveRun = useCallback(() => {
    setActiveRun(null);
    setEvaluating(false);
  }, []);

  return {
    streaming,
    evaluating,
    retryingTarget,
    activeRun,
    streamError,
    startStream,
    retrySide,
    abortStream,
    clearActiveRun,
  };
}
