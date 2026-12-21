import type {
  ArenaMode,
  EvalRubric,
  RetrievalSnapshot,
  RetrievalTelemetry,
  RetrievedChunk,
  SidePipelineConfig,
} from "../../../api/types";
import { sanitizeExternalHttpUrl } from "../../../utils/safeMarkdown";
import { classifySideFailureClient } from "./failureTaxonomy";
import type { ParsedArenaResultRun, ParsedSideEval, ParsedSideMetrics } from "./types";

export interface IntermediateParsedPayload {
  runs: ParsedArenaResultRun[];
  explicitSideA?: string;
  explicitSideB?: string;
}

export function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return null;
}

function parseJsonMaybe(value: unknown): Record<string, unknown> | null {
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (!trimmed) {
      return null;
    }
    try {
      return asRecord(JSON.parse(trimmed));
    } catch {
      return null;
    }
  }
  return asRecord(value);
}

function strVal(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function numVal(value: unknown, fallback = 0): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

function optNumVal(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function boolVal(value: unknown, fallback = false): boolean {
  return typeof value === "boolean" ? value : fallback;
}

function formatRetrievalModeLabel(mode: string): string {
  switch (mode) {
    case "dense_only":
      return "Dense Only";
    case "sparse_only":
      return "Sparse Only";
    case "hybrid_rrf":
      return "Hybrid RRF";
    default:
      return mode.replace(/_/g, " ");
  }
}

export function buildSuiteDescriptor(
  retrievalMode: string,
  useReranker: boolean,
  topK: number,
  maxContextTokens: number | null
): { suiteKey: string; suiteLabel: string } {
  const capSuffix = maxContextTokens ? ` · ${maxContextTokens}t` : "";
  const rerankLabel = useReranker ? " + FlashRank" : "";
  const suiteKey = `${retrievalMode}|${useReranker ? "1" : "0"}|${topK}|${maxContextTokens ?? ""}`;
  const suiteLabel = `${formatRetrievalModeLabel(retrievalMode)}${rerankLabel} · K=${topK}${capSuffix}`;
  return { suiteKey, suiteLabel };
}

function parseSideMetrics(
  raw: Record<string, unknown> | null,
  fallbackModel: string
): ParsedSideMetrics {
  return {
    model: strVal(raw?.model, fallbackModel) || fallbackModel,
    ttftMs: optNumVal(raw?.ttft_ms),
    totalMs: numVal(raw?.total_ms, 0),
    inputTokens: numVal(raw?.input_tokens, 0),
    outputTokens: numVal(raw?.output_tokens, 0),
    costUsd: numVal(raw?.cost_usd, 0),
    error: typeof raw?.error === "string" && raw.error ? raw.error : null,
  };
}

function parseSideEval(raw: Record<string, unknown> | null): ParsedSideEval | null {
  if (!raw) {
    return null;
  }
  const citationCheck = asRecord(raw.citation_check);
  const invalidList = Array.isArray(citationCheck?.invalid_indices)
    ? citationCheck.invalid_indices.filter(
        (n): n is number => typeof n === "number" && Number.isFinite(n)
      )
    : [];
  return {
    faithfulness: numVal(raw.faithfulness, 0),
    answerRelevancy: numVal(raw.answer_relevancy, 0),
    citationAccuracy: numVal(raw.citation_accuracy, 0),
    notes: strVal(raw.notes, ""),
    totalCitations: numVal(citationCheck?.total_citations, 0),
    invalidCitations: invalidList.length,
    invalidIndices: invalidList,
    abstained: typeof raw.abstained === "boolean" ? raw.abstained : null,
  };
}

function parseRetrievedChunk(raw: unknown): RetrievedChunk | null {
  const rec = asRecord(raw);
  if (!rec) {
    return null;
  }
  const chunkId = strVal(rec.chunk_id, "");
  const sourceChunkId = strVal(rec.source_chunk_id, chunkId);
  if (!chunkId) {
    return null;
  }
  const levelRaw = strVal(rec.chunk_level, "standard");
  const chunkLevel: "standard" | "parent" | "child" =
    levelRaw === "parent" || levelRaw === "child" ? levelRaw : "standard";
  return {
    chunk_id: chunkId,
    source_chunk_id: sourceChunkId,
    parent_chunk_id: typeof rec.parent_chunk_id === "string" ? rec.parent_chunk_id : null,
    chunk_level: chunkLevel,
    chunk_index: Math.round(numVal(rec.chunk_index, 0)),
    content: strVal(rec.content, ""),
    matched_excerpt: typeof rec.matched_excerpt === "string" ? rec.matched_excerpt : null,
    token_count: Math.round(numVal(rec.token_count, 0)),
    page_number: optNumVal(rec.page_number),
    section_path: typeof rec.section_path === "string" ? rec.section_path : null,
    dense_score: optNumVal(rec.dense_score),
    sparse_score: optNumVal(rec.sparse_score),
    rrf_score: numVal(rec.rrf_score, 0),
    rerank_score: optNumVal(rec.rerank_score),
    raw_rank: Math.max(1, Math.round(numVal(rec.raw_rank, 1))),
    final_rank: Math.max(1, Math.round(numVal(rec.final_rank, 1))),
    matched_child_count: optNumVal(rec.matched_child_count) ?? undefined,
  };
}

function parseRetrievalSnapshot(raw: unknown): RetrievalSnapshot | null {
  const rec = asRecord(raw);
  if (!rec) {
    return null;
  }
  const telRec = asRecord(rec.telemetry);
  if (!telRec) {
    return null;
  }
  const chunks = (Array.isArray(rec.chunks) ? rec.chunks : [])
    .map(parseRetrievedChunk)
    .filter((c): c is RetrievedChunk => c !== null);
  const nearMissChunks = (Array.isArray(rec.near_miss_chunks) ? rec.near_miss_chunks : [])
    .map(parseRetrievedChunk)
    .filter((c): c is RetrievedChunk => c !== null);

  const retrievalModeRaw = strVal(telRec.retrieval_mode, "hybrid_rrf");
  const retrievalMode: RetrievalTelemetry["retrieval_mode"] =
    retrievalModeRaw === "dense_only" || retrievalModeRaw === "sparse_only"
      ? retrievalModeRaw
      : "hybrid_rrf";

  const telemetry: RetrievalTelemetry = {
    embed_ms: numVal(telRec.embed_ms, 0),
    db_search_ms: numVal(telRec.db_search_ms, 0),
    rerank_ms: numVal(telRec.rerank_ms, 0),
    total_ms: numVal(telRec.total_ms, 0),
    dense_candidates: Math.round(numVal(telRec.dense_candidates, 0)),
    sparse_candidates: Math.round(numVal(telRec.sparse_candidates, 0)),
    fused_candidates: Math.round(numVal(telRec.fused_candidates, 0)),
    hydrated_candidates: Math.round(numVal(telRec.hydrated_candidates, 0)),
    reranker_enabled: boolVal(telRec.reranker_enabled, false),
    rerank_candidates: optNumVal(telRec.rerank_candidates) ?? undefined,
    reranker_model: typeof telRec.reranker_model === "string" ? telRec.reranker_model : null,
    llm_reranker_model:
      typeof telRec.llm_reranker_model === "string" ? telRec.llm_reranker_model : null,
    reranker_max_length: optNumVal(telRec.reranker_max_length),
    rerank_timed_out: boolVal(telRec.rerank_timed_out, false),
    rerank_input_tokens: optNumVal(telRec.rerank_input_tokens) ?? undefined,
    rerank_output_tokens: optNumVal(telRec.rerank_output_tokens) ?? undefined,
    rerank_cost_usd: numVal(telRec.rerank_cost_usd, 0),
    strategy: strVal(telRec.strategy, "unknown"),
    retrieval_mode: retrievalMode,
    hydration_enabled:
      typeof telRec.hydration_enabled === "boolean" ? telRec.hydration_enabled : undefined,
    context_tokens: optNumVal(telRec.context_tokens) ?? undefined,
  };

  return {
    chunks,
    near_miss_chunks: nearMissChunks,
    telemetry,
  };
}

function parseIntList(raw: unknown): number[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.filter((v): v is number => typeof v === "number" && Number.isFinite(v));
}

function parseStrList(raw: unknown): string[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.filter((v): v is string => typeof v === "string" && v.trim().length > 0);
}

function parseRubric(value: unknown): EvalRubric {
  if (value === "no_citations" || value === "abstention") {
    return value;
  }
  return "standard";
}

function hasAbstentionTag(rawTags: unknown): boolean {
  return Array.isArray(rawTags) && rawTags.some((tag) => tag === "abstention_probe");
}

function parseWinner(value: unknown): "a" | "b" | "tie" | null {
  if (value === "a" || value === "b" || value === "tie") {
    return value;
  }
  return null;
}

function parseMode(value: unknown): ArenaMode {
  if (value === "model_comparison" || value === "strategy_comparison" || value === "ablation") {
    return value;
  }
  return "strategy_comparison";
}

function withFailures(
  base: Omit<ParsedArenaResultRun, "failureA" | "failureB">
): ParsedArenaResultRun {
  return {
    ...base,
    failureA: classifySideFailureClient(base, "a"),
    failureB: classifySideFailureClient(base, "b"),
  };
}

export function parseLangfuseRow(
  row: Record<string, unknown>,
  idx: number
): ParsedArenaResultRun | null {
  const input = parseJsonMaybe(row.input);
  const output = parseJsonMaybe(row.output);
  if (!input || !output) {
    return null;
  }

  const metricsARaw = asRecord(output.metrics_a);
  const metricsBRaw = asRecord(output.metrics_b);
  if (!metricsARaw || !metricsBRaw) {
    return null;
  }

  const name = strVal(row.name, "");
  if (name && name !== "arena_run") {
    return null;
  }

  const meta = asRecord(row.metadata);
  const cfgA = asRecord(input.config_a);
  const retrievalMode = strVal(cfgA?.retrieval_mode, "hybrid_rrf");
  const useReranker = boolVal(cfgA?.use_reranker, true);
  const topK = Math.max(1, Math.round(numVal(cfgA?.top_k, 5)));
  const maxContextTokens = optNumVal(cfgA?.max_context_tokens);
  const { suiteKey, suiteLabel } = buildSuiteDescriptor(
    retrievalMode,
    useReranker,
    topK,
    maxContextTokens
  );

  const modelA = strVal(input.model_a, strVal(metricsARaw.model, "Side A"));
  const modelB = strVal(input.model_b, strVal(metricsBRaw.model, "Side B"));
  const evalRaw = asRecord(output.eval_result);
  const rubric = parseRubric(evalRaw?.rubric);
  const isAbstentionProbe =
    input.expect_abstention === true || rubric === "abstention" || hasAbstentionTag(row.tags);

  return withFailures({
    id: strVal(row.id, `run-${idx}`),
    traceId: strVal(row.traceId, ""),
    runId: strVal(meta?.run_id, strVal(row.id, `run-${idx}`)),
    startTime: strVal(row.startTime, ""),
    endTime: strVal(row.endTime, ""),
    totalSpanMs: numVal(row.latencyMs, 0),
    query: strVal(input.query, ""),
    mode: parseMode(input.mode),
    rubric,
    isAbstentionProbe,
    suiteKey,
    suiteLabel,
    retrievalMode,
    useReranker,
    topK,
    maxContextTokens,
    indexAId: strVal(input.index_a_id, ""),
    indexBId: strVal(input.index_b_id, ""),
    modelA,
    modelB,
    judgeModel: strVal(evalRaw?.judge_model, ""),
    evalMs: optNumVal(evalRaw?.eval_ms),
    usedFallback: boolVal(evalRaw?.used_fallback, false),
    winner: parseWinner(evalRaw?.winner ?? output.winner),
    reasoning: strVal(evalRaw?.reasoning, ""),
    responseA: strVal(output.response_a, ""),
    responseB: strVal(output.response_b, ""),
    metricsA: parseSideMetrics(metricsARaw, modelA),
    metricsB: parseSideMetrics(metricsBRaw, modelB),
    rerankCostUsdA: numVal(output.rerank_cost_usd_a, 0),
    rerankCostUsdB: numVal(output.rerank_cost_usd_b, 0),
    evalA: parseSideEval(asRecord(evalRaw?.side_a)),
    evalB: parseSideEval(asRecord(evalRaw?.side_b)),
    retrievalA: parseRetrievalSnapshot(output.retrieval_a),
    retrievalB: parseRetrievalSnapshot(output.retrieval_b),
    configA: (cfgA as SidePipelineConfig | null) ?? null,
    configB: (asRecord(input.config_b) as SidePipelineConfig | null) ?? null,
    langfuseTraceUrl: null,
    category: null,
    expectedPages: [],
    expectedFacts: [],
  });
}

export function parseBatchScorecardPayload(
  obj: Record<string, unknown>
): IntermediateParsedPayload {
  const rawRuns = Array.isArray(obj.runs) ? obj.runs : [];
  const sideALabel = strVal(obj.side_a_label, "Side A") || "Side A";
  const sideBLabel = strVal(obj.side_b_label, "Side B") || "Side B";
  const mode = parseMode(obj.mode);

  const runs: ParsedArenaResultRun[] = [];
  rawRuns.forEach((entry, idx) => {
    const rec = asRecord(entry);
    if (!rec) {
      return;
    }
    const metricsARaw = asRecord(rec.metrics_a);
    const metricsBRaw = asRecord(rec.metrics_b);
    if (!metricsARaw || !metricsBRaw) {
      return;
    }
    const evalRaw = asRecord(rec.eval_result);
    const metricsA = parseSideMetrics(metricsARaw, sideALabel);
    const metricsB = parseSideMetrics(metricsBRaw, sideBLabel);
    const rubric = parseRubric(evalRaw?.rubric);
    const isAbstentionProbe =
      rec.expect_abstention === true ||
      rec.category === "abstention_probe" ||
      rubric === "abstention";

    runs.push(
      withFailures({
        id: strVal(rec.run_id, `batch-${idx}`),
        traceId: "",
        runId: strVal(rec.run_id, `batch-${idx}`),
        startTime: "",
        endTime: "",
        totalSpanMs: Math.max(metricsA.totalMs, metricsB.totalMs),
        query: strVal(rec.query, `Query ${idx + 1}`),
        mode,
        rubric,
        isAbstentionProbe,
        suiteKey: "batch_suite",
        suiteLabel: strVal(obj.document_filename, "Batch Suite") || "Batch Suite",
        retrievalMode: "batch",
        useReranker: true,
        topK: 0,
        maxContextTokens: null,
        indexAId: "",
        indexBId: "",
        modelA: metricsA.model,
        modelB: metricsB.model,
        judgeModel: strVal(evalRaw?.judge_model, ""),
        evalMs: optNumVal(evalRaw?.eval_ms),
        usedFallback: boolVal(evalRaw?.used_fallback, false),
        winner: parseWinner(evalRaw?.winner ?? rec.winner),
        reasoning: strVal(evalRaw?.reasoning, ""),
        responseA: strVal(rec.response_a, ""),
        responseB: strVal(rec.response_b, ""),
        metricsA,
        metricsB,
        rerankCostUsdA: numVal(rec.rerank_cost_usd_a, 0),
        rerankCostUsdB: numVal(rec.rerank_cost_usd_b, 0),
        evalA: parseSideEval(asRecord(evalRaw?.side_a)),
        evalB: parseSideEval(asRecord(evalRaw?.side_b)),
        retrievalA: parseRetrievalSnapshot(rec.retrieval_a),
        retrievalB: parseRetrievalSnapshot(rec.retrieval_b),
        configA: (asRecord(rec.config_a) as SidePipelineConfig | null) ?? null,
        configB: (asRecord(rec.config_b) as SidePipelineConfig | null) ?? null,
        langfuseTraceUrl: sanitizeExternalHttpUrl(rec.langfuse_trace_url),
        category: typeof rec.category === "string" ? rec.category : null,
        expectedPages: parseIntList(rec.expected_pages),
        expectedFacts: parseStrList(rec.expected_facts),
      })
    );
  });

  if (runs.length === 0) {
    throw new Error("No valid Arena runs were found in this JSON file.");
  }

  return { runs, explicitSideA: sideALabel, explicitSideB: sideBLabel };
}

export function parseNativeBenchmarkPayload(
  obj: Record<string, unknown>
): IntermediateParsedPayload {
  const rawRuns = Array.isArray(obj.runs) ? obj.runs : [];
  const explicitSideA =
    typeof obj.side_a_label === "string" && obj.side_a_label ? obj.side_a_label : undefined;
  const explicitSideB =
    typeof obj.side_b_label === "string" && obj.side_b_label ? obj.side_b_label : undefined;

  const runs: ParsedArenaResultRun[] = [];
  rawRuns.forEach((entry, idx) => {
    const rec = asRecord(entry);
    if (!rec) {
      return;
    }
    const metricsARaw = asRecord(rec.metrics_a);
    const metricsBRaw = asRecord(rec.metrics_b);
    if (!metricsARaw || !metricsBRaw) {
      return;
    }
    const retrievalA = parseRetrievalSnapshot(rec.retrieval_a);
    const retrievalB = parseRetrievalSnapshot(rec.retrieval_b);
    const cfgARec = asRecord(rec.config_a);
    const cfgBRec = asRecord(rec.config_b);
    const retrievalMode = strVal(
      cfgARec?.retrieval_mode,
      retrievalA?.telemetry.retrieval_mode ?? "hybrid_rrf"
    );
    const useReranker = boolVal(
      cfgARec?.use_reranker,
      retrievalA?.telemetry.reranker_enabled ?? true
    );
    const topK = Math.max(
      1,
      Math.round(numVal(cfgARec?.top_k, retrievalA?.chunks.length || 5))
    );
    const maxContextTokens = optNumVal(cfgARec?.max_context_tokens);
    const derivedSuite = buildSuiteDescriptor(
      retrievalMode,
      useReranker,
      topK,
      maxContextTokens
    );
    const suiteKey = strVal(rec.suite_key, derivedSuite.suiteKey) || derivedSuite.suiteKey;
    const suiteLabel = strVal(rec.suite_label, derivedSuite.suiteLabel) || derivedSuite.suiteLabel;

    const modelA = strVal(rec.model_a, strVal(metricsARaw.model, "Side A"));
    const modelB = strVal(rec.model_b, strVal(metricsBRaw.model, "Side B"));
    const metricsA = parseSideMetrics(metricsARaw, modelA);
    const metricsB = parseSideMetrics(metricsBRaw, modelB);
    const evalRaw = asRecord(rec.eval_result);
    const rubric = parseRubric(evalRaw?.rubric);
    const isAbstentionProbe =
      rec.expect_abstention === true ||
      rec.category === "abstention_probe" ||
      rubric === "abstention";
    const runId = strVal(rec.id, `report-run-${idx}`);

    runs.push(
      withFailures({
        id: runId,
        traceId: strVal(rec.langfuse_trace_id, ""),
        runId,
        startTime: strVal(rec.created_at, ""),
        endTime: strVal(rec.created_at, ""),
        totalSpanMs: Math.max(metricsA.totalMs, metricsB.totalMs),
        query: strVal(rec.query, `Query ${idx + 1}`),
        mode: parseMode(rec.mode),
        rubric,
        isAbstentionProbe,
        suiteKey,
        suiteLabel,
        retrievalMode,
        useReranker,
        topK,
        maxContextTokens,
        indexAId: strVal(rec.index_a_id, ""),
        indexBId: strVal(rec.index_b_id, ""),
        modelA,
        modelB,
        judgeModel: strVal(evalRaw?.judge_model, ""),
        evalMs: optNumVal(evalRaw?.eval_ms),
        usedFallback: boolVal(evalRaw?.used_fallback, false),
        winner: parseWinner(evalRaw?.winner),
        reasoning: strVal(evalRaw?.reasoning, ""),
        responseA: strVal(rec.response_a, ""),
        responseB: strVal(rec.response_b, ""),
        metricsA,
        metricsB,
        rerankCostUsdA: retrievalA?.telemetry.rerank_cost_usd ?? 0,
        rerankCostUsdB: retrievalB?.telemetry.rerank_cost_usd ?? 0,
        evalA: parseSideEval(asRecord(evalRaw?.side_a)),
        evalB: parseSideEval(asRecord(evalRaw?.side_b)),
        retrievalA,
        retrievalB,
        configA: (cfgARec as SidePipelineConfig | null) ?? null,
        configB: (cfgBRec as SidePipelineConfig | null) ?? null,
        langfuseTraceUrl: sanitizeExternalHttpUrl(rec.langfuse_trace_url),
        category: typeof rec.category === "string" ? rec.category : null,
        expectedPages: parseIntList(rec.expected_pages),
        expectedFacts: parseStrList(rec.expected_facts),
      })
    );
  });

  if (runs.length === 0) {
    throw new Error("No valid benchmark runs were found in this report payload.");
  }

  return { runs, explicitSideA, explicitSideB };
}
