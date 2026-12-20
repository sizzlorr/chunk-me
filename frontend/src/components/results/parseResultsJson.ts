import type {
  ArenaEvalResult,
  ArenaMode,
  BenchmarkReportPayload,
  BenchmarkReportRunEntry,
  EvalRubric,
  FailureBucketName,
  FailureTaxonomyCounts,
  FailureTaxonomySummary,
  RetrievalSnapshot,
  RetrievalTelemetry,
  RetrievedChunk,
  SideEvalScore,
  SidePipelineConfig,
} from "../../api/types";
import { sanitizeExternalHttpUrl } from "../../utils/safeMarkdown";

export interface ParsedSideMetrics {
  model: string;
  ttftMs: number | null;
  totalMs: number;
  inputTokens: number;
  outputTokens: number;
  costUsd: number;
  error: string | null;
}

export interface ParsedSideEval {
  faithfulness: number;
  answerRelevancy: number;
  citationAccuracy: number;
  notes: string;
  totalCitations: number;
  invalidCitations: number;
  invalidIndices: number[];
  abstained: boolean | null;
}

export interface ParsedArenaResultRun {
  id: string;
  traceId: string;
  runId: string;
  startTime: string;
  endTime: string;
  totalSpanMs: number;
  query: string;
  mode: ArenaMode;
  rubric: EvalRubric;
  isAbstentionProbe: boolean;
  suiteKey: string;
  suiteLabel: string;
  retrievalMode: string;
  useReranker: boolean;
  topK: number;
  maxContextTokens: number | null;
  indexAId: string;
  indexBId: string;
  modelA: string;
  modelB: string;
  judgeModel: string;
  evalMs: number | null;
  usedFallback: boolean;
  winner: "a" | "b" | "tie" | null;
  reasoning: string;
  responseA: string;
  responseB: string;
  metricsA: ParsedSideMetrics;
  metricsB: ParsedSideMetrics;
  rerankCostUsdA: number;
  rerankCostUsdB: number;
  evalA: ParsedSideEval | null;
  evalB: ParsedSideEval | null;
  retrievalA: RetrievalSnapshot | null;
  retrievalB: RetrievalSnapshot | null;
  configA: SidePipelineConfig | null;
  configB: SidePipelineConfig | null;
  langfuseTraceUrl: string | null;
  category: string | null;
  expectedPages: number[];
  expectedFacts: string[];
  failureA: FailureBucketName | null;
  failureB: FailureBucketName | null;
}

export interface SuiteSummary {
  suiteKey: string;
  suiteLabel: string;
  retrievalMode: string;
  useReranker: boolean;
  topK: number;
  runsCount: number;
  answerableCount: number;
  abstentionCount: number;
  abstentionPassA: number;
  abstentionPassB: number;
  winsA: number;
  winsB: number;
  ties: number;
  avgFaithA: number | null;
  avgFaithB: number | null;
  avgRelA: number | null;
  avgRelB: number | null;
  avgCitA: number | null;
  avgCitB: number | null;
  avgCompositeA: number | null;
  avgCompositeB: number | null;
  avgTtftA: number | null;
  avgTtftB: number | null;
  avgTotalMsA: number;
  avgTotalMsB: number;
  avgEmbedMsA: number | null;
  avgEmbedMsB: number | null;
  avgDbSearchMsA: number | null;
  avgDbSearchMsB: number | null;
  avgRerankMsA: number | null;
  avgRerankMsB: number | null;
  avgGenTailMsA: number | null;
  avgGenTailMsB: number | null;
  avgInputTokensA: number;
  avgInputTokensB: number;
  totalCostUsdA: number;
  totalCostUsdB: number;
  totalCostUsd: number;
}

export interface ParsedResultsDataset {
  sourceLabel: string;
  runs: ParsedArenaResultRun[];
  suites: SuiteSummary[];
  defaultSideALabel: string;
  defaultSideBLabel: string;
  distinctQueries: string[];
  judgeModels: string[];
  modelsUsed: string[];
  timeRange: { start: string; end: string } | null;
  failureTaxonomy: FailureTaxonomySummary;
  hasRetrievalSnapshots: boolean;
}

const KNOWN_STRATEGY_LABELS: Record<string, string> = {
  "53823564-8e4e-4a2e-b61e-eac916b4a9b6": "Recursive (fixed-window)",
  "125ad480-6a9a-4ad1-85ff-7fcac8468535": "Markdown Header",
};

function asRecord(value: unknown): Record<string, unknown> | null {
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

function meanOf(values: number[]): number | null {
  if (values.length === 0) {
    return null;
  }
  return values.reduce((acc, val) => acc + val, 0) / values.length;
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

function parseSideMetrics(raw: Record<string, unknown> | null, fallbackModel: string): ParsedSideMetrics {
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
    ? citationCheck.invalid_indices.filter((n): n is number => typeof n === "number" && Number.isFinite(n))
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

function chunkMatchesGroundTruth(
  chunk: RetrievedChunk,
  expectedPages: number[],
  expectedFacts: string[]
): boolean {
  if (expectedPages.length > 0 && chunk.page_number !== null && expectedPages.includes(chunk.page_number)) {
    return true;
  }
  if (expectedFacts.length > 0) {
    const lowered = chunk.content.toLowerCase();
    return expectedFacts.some((fact) => fact.trim() && lowered.includes(fact.trim().toLowerCase()));
  }
  return false;
}

export function classifySideFailureClient(
  run: Omit<ParsedArenaResultRun, "failureA" | "failureB">,
  side: "a" | "b"
): FailureBucketName | null {
  const evalSide = side === "a" ? run.evalA : run.evalB;
  const metrics = side === "a" ? run.metricsA : run.metricsB;
  const retrieval = side === "a" ? run.retrievalA : run.retrievalB ?? run.retrievalA;
  const isAbstention = run.isAbstentionProbe || run.rubric === "abstention";

  if (isAbstention) {
    if (!evalSide) {
      return metrics.error ? "abstention_error" : null;
    }
    const passed =
      evalSide.faithfulness >= 0.8 &&
      (run.rubric === "abstention" ? evalSide.answerRelevancy >= 0.8 : evalSide.abstained === true);
    return passed ? null : "abstention_error";
  }

  if (!evalSide) {
    return null;
  }

  const hasInvalidCit = evalSide.invalidIndices.length > 0;
  const falseAbstained = evalSide.abstained === true;
  const isFailure =
    evalSide.faithfulness < 0.7 ||
    evalSide.answerRelevancy < 0.7 ||
    hasInvalidCit ||
    falseAbstained;

  if (!isFailure) {
    return null;
  }

  const chunks = retrieval?.chunks ?? [];
  const nearMisses = retrieval?.near_miss_chunks ?? [];
  const rerankerEnabled = Boolean(retrieval?.telemetry.reranker_enabled);
  const topK = Math.max(chunks.length, 1);

  if (run.expectedPages.length > 0 || run.expectedFacts.length > 0) {
    const inChunks = chunks.some((c) =>
      chunkMatchesGroundTruth(c, run.expectedPages, run.expectedFacts)
    );
    const matchingNear = nearMisses.filter((c) =>
      chunkMatchesGroundTruth(c, run.expectedPages, run.expectedFacts)
    );
    if (!inChunks && matchingNear.length > 0) {
      if (rerankerEnabled && matchingNear.some((c) => c.raw_rank <= topK)) {
        return "reranker_demotion";
      }
      return "cutoff_miss";
    }
    if (!inChunks) {
      return "retrieval_or_chunking_miss";
    }
    if (falseAbstained) {
      return "abstention_error";
    }
    return "synthesis_or_citation_error";
  }

  if (falseAbstained) {
    if (rerankerEnabled && nearMisses.some((c) => c.raw_rank <= topK)) {
      return "reranker_demotion";
    }
    if (chunks.length === 0) {
      return "retrieval_or_chunking_miss";
    }
    return "abstention_error";
  }

  if (hasInvalidCit || (evalSide.faithfulness < 0.7 && evalSide.answerRelevancy >= 0.7)) {
    return "synthesis_or_citation_error";
  }

  if (evalSide.answerRelevancy < 0.7) {
    if (rerankerEnabled && nearMisses.some((c) => c.raw_rank <= topK)) {
      return "reranker_demotion";
    }
    if (nearMisses.some((c) => c.final_rank <= topK + 5)) {
      return "cutoff_miss";
    }
    if (evalSide.faithfulness >= 0.8 || chunks.length === 0) {
      return "retrieval_or_chunking_miss";
    }
  }

  return "synthesis_or_citation_error";
}

function emptyCounts(): FailureTaxonomyCounts {
  return {
    reranker_demotion: 0,
    cutoff_miss: 0,
    retrieval_or_chunking_miss: 0,
    synthesis_or_citation_error: 0,
    abstention_error: 0,
    total_failures: 0,
  };
}

export function computeFailureTaxonomyClient(runs: ParsedArenaResultRun[]): FailureTaxonomySummary {
  const sideA = emptyCounts();
  const sideB = emptyCounts();
  const combined = emptyCounts();

  for (const run of runs) {
    if (run.failureA) {
      sideA[run.failureA] += 1;
      sideA.total_failures += 1;
      combined[run.failureA] += 1;
      combined.total_failures += 1;
    }
    if (run.failureB) {
      sideB[run.failureB] += 1;
      sideB.total_failures += 1;
      combined[run.failureB] += 1;
      combined.total_failures += 1;
    }
  }

  return { side_a: sideA, side_b: sideB, combined };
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

function passedAbstentionSide(ev: ParsedSideEval | null, rubric: EvalRubric): boolean {
  if (!ev || ev.faithfulness < 0.8) {
    return false;
  }
  return rubric === "abstention" ? ev.answerRelevancy >= 0.8 : ev.abstained === true;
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

function parseLangfuseRow(row: Record<string, unknown>, idx: number): ParsedArenaResultRun | null {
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
    input.expect_abstention === true ||
    rubric === "abstention" ||
    hasAbstentionTag(row.tags);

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

function parseBatchScorecardPayload(
  obj: Record<string, unknown>,
  sourceLabel: string
): ParsedResultsDataset {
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

  return finalizeDataset(runs, sourceLabel, sideALabel, sideBLabel);
}

function parseNativeBenchmarkPayload(
  obj: Record<string, unknown>,
  sourceLabel: string
): ParsedResultsDataset {
  const rawRuns = Array.isArray(obj.runs) ? obj.runs : [];
  const explicitSideA = typeof obj.side_a_label === "string" && obj.side_a_label ? obj.side_a_label : undefined;
  const explicitSideB = typeof obj.side_b_label === "string" && obj.side_b_label ? obj.side_b_label : undefined;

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

  return finalizeDataset(runs, sourceLabel, explicitSideA, explicitSideB);
}

function sortSuites(a: SuiteSummary, b: SuiteSummary): number {
  const modeRank = (mode: string) =>
    mode === "dense_only" ? 0 : mode === "sparse_only" ? 1 : mode === "hybrid_rrf" ? 2 : 3;
  const diffMode = modeRank(a.retrievalMode) - modeRank(b.retrievalMode);
  if (diffMode !== 0) {
    return diffMode;
  }
  if (a.useReranker !== b.useReranker) {
    return a.useReranker ? 1 : -1;
  }
  if (a.topK !== b.topK) {
    return a.topK - b.topK;
  }
  return a.suiteLabel.localeCompare(b.suiteLabel);
}

export function runTotalCostUsd(run: ParsedArenaResultRun): number {
  return run.metricsA.costUsd + run.metricsB.costUsd + run.rerankCostUsdA + run.rerankCostUsdB;
}

export function compositeScore(ev: ParsedSideEval | null): number | null {
  if (!ev) {
    return null;
  }
  return 0.45 * ev.faithfulness + 0.35 * ev.answerRelevancy + 0.2 * ev.citationAccuracy;
}

export function summarizeRuns(
  runs: ParsedArenaResultRun[],
  suiteKey: string,
  suiteLabel: string
): SuiteSummary {
  const first = runs[0];
  let answerableCount = 0;
  let abstentionCount = 0;
  let abstentionPassA = 0;
  let abstentionPassB = 0;
  let winsA = 0;
  let winsB = 0;
  let ties = 0;
  const faithA: number[] = [];
  const faithB: number[] = [];
  const relA: number[] = [];
  const relB: number[] = [];
  const citA: number[] = [];
  const citB: number[] = [];
  const compA: number[] = [];
  const compB: number[] = [];
  const ttftA: number[] = [];
  const ttftB: number[] = [];
  const totalMsA: number[] = [];
  const totalMsB: number[] = [];
  const embedMsA: number[] = [];
  const embedMsB: number[] = [];
  const dbSearchMsA: number[] = [];
  const dbSearchMsB: number[] = [];
  const rerankMsA: number[] = [];
  const rerankMsB: number[] = [];
  const genTailMsA: number[] = [];
  const genTailMsB: number[] = [];
  const inTokA: number[] = [];
  const inTokB: number[] = [];
  let totalCostUsdA = 0;
  let totalCostUsdB = 0;
  let totalCostUsd = 0;

  for (const run of runs) {
    if (run.isAbstentionProbe) {
      abstentionCount += 1;
      if (passedAbstentionSide(run.evalA, run.rubric)) {
        abstentionPassA += 1;
      }
      if (passedAbstentionSide(run.evalB, run.rubric)) {
        abstentionPassB += 1;
      }
    } else {
      answerableCount += 1;
      if (run.winner === "a") winsA += 1;
      else if (run.winner === "b") winsB += 1;
      else if (run.winner === "tie") ties += 1;

      if (run.evalA && run.evalB) {
        faithA.push(run.evalA.faithfulness);
        faithB.push(run.evalB.faithfulness);
        relA.push(run.evalA.answerRelevancy);
        relB.push(run.evalB.answerRelevancy);
        citA.push(run.evalA.citationAccuracy);
        citB.push(run.evalB.citationAccuracy);
        const ca = compositeScore(run.evalA);
        const cb = compositeScore(run.evalB);
        if (ca !== null) compA.push(ca);
        if (cb !== null) compB.push(cb);
      }
    }

    if (run.metricsA.ttftMs !== null && run.metricsA.ttftMs > 0) ttftA.push(run.metricsA.ttftMs);
    if (run.metricsB.ttftMs !== null && run.metricsB.ttftMs > 0) ttftB.push(run.metricsB.ttftMs);
    if (run.metricsA.totalMs > 0) {
      totalMsA.push(run.metricsA.totalMs);
      genTailMsA.push(Math.max(0, run.metricsA.totalMs - (run.metricsA.ttftMs ?? 0)));
    }
    if (run.metricsB.totalMs > 0) {
      totalMsB.push(run.metricsB.totalMs);
      genTailMsB.push(Math.max(0, run.metricsB.totalMs - (run.metricsB.ttftMs ?? 0)));
    }
    if (run.retrievalA) {
      embedMsA.push(run.retrievalA.telemetry.embed_ms);
      dbSearchMsA.push(run.retrievalA.telemetry.db_search_ms);
      rerankMsA.push(run.retrievalA.telemetry.rerank_ms);
    }
    const retB = run.retrievalB ?? run.retrievalA;
    if (retB) {
      embedMsB.push(retB.telemetry.embed_ms);
      dbSearchMsB.push(retB.telemetry.db_search_ms);
      rerankMsB.push(retB.telemetry.rerank_ms);
    }
    inTokA.push(run.metricsA.inputTokens);
    inTokB.push(run.metricsB.inputTokens);
    totalCostUsdA += run.metricsA.costUsd + run.rerankCostUsdA;
    totalCostUsdB += run.metricsB.costUsd + run.rerankCostUsdB;
    totalCostUsd += runTotalCostUsd(run);
  }

  return {
    suiteKey,
    suiteLabel,
    retrievalMode: first?.retrievalMode ?? "unknown",
    useReranker: first?.useReranker ?? false,
    topK: first?.topK ?? 0,
    runsCount: runs.length,
    answerableCount,
    abstentionCount,
    abstentionPassA,
    abstentionPassB,
    winsA,
    winsB,
    ties,
    avgFaithA: meanOf(faithA),
    avgFaithB: meanOf(faithB),
    avgRelA: meanOf(relA),
    avgRelB: meanOf(relB),
    avgCitA: meanOf(citA),
    avgCitB: meanOf(citB),
    avgCompositeA: meanOf(compA),
    avgCompositeB: meanOf(compB),
    avgTtftA: meanOf(ttftA),
    avgTtftB: meanOf(ttftB),
    avgTotalMsA: meanOf(totalMsA) ?? 0,
    avgTotalMsB: meanOf(totalMsB) ?? 0,
    avgEmbedMsA: meanOf(embedMsA),
    avgEmbedMsB: meanOf(embedMsB),
    avgDbSearchMsA: meanOf(dbSearchMsA),
    avgDbSearchMsB: meanOf(dbSearchMsB),
    avgRerankMsA: meanOf(rerankMsA),
    avgRerankMsB: meanOf(rerankMsB),
    avgGenTailMsA: meanOf(genTailMsA),
    avgGenTailMsB: meanOf(genTailMsB),
    avgInputTokensA: meanOf(inTokA) ?? 0,
    avgInputTokensB: meanOf(inTokB) ?? 0,
    totalCostUsdA,
    totalCostUsdB,
    totalCostUsd,
  };
}

function finalizeDataset(
  runs: ParsedArenaResultRun[],
  sourceLabel: string,
  explicitSideA?: string,
  explicitSideB?: string
): ParsedResultsDataset {
  const bySuite = new Map<string, ParsedArenaResultRun[]>();
  for (const run of runs) {
    const bucket = bySuite.get(run.suiteKey);
    if (bucket) {
      bucket.push(run);
    } else {
      bySuite.set(run.suiteKey, [run]);
    }
  }

  const suites = Array.from(bySuite.entries())
    .map(([key, suiteRuns]) => summarizeRuns(suiteRuns, key, suiteRuns[0].suiteLabel))
    .sort(sortSuites);

  const suiteOrder = new Map(suites.map((suite, idx) => [suite.suiteKey, idx]));
  const orderedRuns = [...runs].sort((a, b) => {
    const sa = suiteOrder.get(a.suiteKey) ?? 0;
    const sb = suiteOrder.get(b.suiteKey) ?? 0;
    if (sa !== sb) {
      return sa - sb;
    }
    return a.startTime.localeCompare(b.startTime);
  });

  const first = orderedRuns[0];
  let defaultSideALabel = explicitSideA ?? "";
  let defaultSideBLabel = explicitSideB ?? "";
  if (!defaultSideALabel) {
    if (first.indexAId && KNOWN_STRATEGY_LABELS[first.indexAId]) {
      defaultSideALabel = KNOWN_STRATEGY_LABELS[first.indexAId];
    } else if (first.mode === "model_comparison") {
      defaultSideALabel = first.modelA;
    } else if (first.indexAId) {
      defaultSideALabel = `Side A (${first.indexAId.slice(0, 6)})`;
    } else {
      defaultSideALabel = "Side A";
    }
  }
  if (!defaultSideBLabel) {
    if (first.indexBId && KNOWN_STRATEGY_LABELS[first.indexBId]) {
      defaultSideBLabel = KNOWN_STRATEGY_LABELS[first.indexBId];
    } else if (first.mode === "model_comparison") {
      defaultSideBLabel = first.modelB;
    } else if (first.indexBId) {
      defaultSideBLabel = `Side B (${first.indexBId.slice(0, 6)})`;
    } else {
      defaultSideBLabel = "Side B";
    }
  }

  const distinctQueries: string[] = [];
  const seenQueries = new Set<string>();
  const judgeModelsSet = new Set<string>();
  const modelsUsedSet = new Set<string>();
  const times: string[] = [];

  for (const run of orderedRuns) {
    if (run.query && !seenQueries.has(run.query)) {
      seenQueries.add(run.query);
      distinctQueries.push(run.query);
    }
    if (run.judgeModel) judgeModelsSet.add(run.judgeModel);
    if (run.metricsA.model) modelsUsedSet.add(run.metricsA.model);
    if (run.metricsB.model) modelsUsedSet.add(run.metricsB.model);
    if (run.startTime) times.push(run.startTime);
    if (run.endTime) times.push(run.endTime);
  }
  times.sort();

  return {
    sourceLabel,
    runs: orderedRuns,
    suites,
    defaultSideALabel,
    defaultSideBLabel,
    distinctQueries,
    judgeModels: Array.from(judgeModelsSet),
    modelsUsed: Array.from(modelsUsedSet),
    timeRange: times.length >= 2 ? { start: times[0], end: times[times.length - 1] } : null,
    failureTaxonomy: computeFailureTaxonomyClient(orderedRuns),
    hasRetrievalSnapshots: orderedRuns.some(
      (run) => run.retrievalA !== null || run.retrievalB !== null
    ),
  };
}

export function parseResultsPayload(raw: unknown, sourceLabel: string): ParsedResultsDataset {
  if (Array.isArray(raw)) {
    const runs: ParsedArenaResultRun[] = [];
    raw.forEach((item, idx) => {
      const rec = asRecord(item);
      if (!rec) {
        return;
      }
      const parsed = parseLangfuseRow(rec, idx);
      if (parsed) {
        runs.push(parsed);
      }
    });
    if (runs.length === 0) {
      throw new Error("No valid `arena_run` records found in this JSON array.");
    }
    return finalizeDataset(runs, sourceLabel);
  }

  const obj = asRecord(raw);
  if (obj && obj.schema_version === 1 && Array.isArray(obj.runs)) {
    return parseNativeBenchmarkPayload(obj, sourceLabel);
  }
  if (obj && Array.isArray(obj.runs)) {
    return parseBatchScorecardPayload(obj, sourceLabel);
  }

  throw new Error(
    "Unsupported JSON format. Expected a ChunkMe Benchmark Report, Langfuse Arena export array, or Batch Scorecard JSON file."
  );
}

function csvEscape(value: string | number | null): string {
  const str = value === null ? "" : String(value);
  if (/[",\n\r]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function buildCsvExport(
  runs: ParsedArenaResultRun[],
  sideALabel: string,
  sideBLabel: string
): string {
  const header = [
    "suite",
    "query",
    "winner",
    "side_a_label",
    "side_b_label",
    "faithfulness_a",
    "faithfulness_b",
    "relevancy_a",
    "relevancy_b",
    "citation_a",
    "citation_b",
    "ttft_a_ms",
    "ttft_b_ms",
    "total_a_ms",
    "total_b_ms",
    "input_tokens_a",
    "input_tokens_b",
    "cost_usd_total",
    "trace_id",
  ];
  const rows = runs.map((r) => [
    r.suiteLabel,
    r.query,
    r.winner ?? "",
    sideALabel,
    sideBLabel,
    r.evalA?.faithfulness ?? "",
    r.evalB?.faithfulness ?? "",
    r.evalA?.answerRelevancy ?? "",
    r.evalB?.answerRelevancy ?? "",
    r.evalA?.citationAccuracy ?? "",
    r.evalB?.citationAccuracy ?? "",
    r.metricsA.ttftMs ?? "",
    r.metricsB.ttftMs ?? "",
    r.metricsA.totalMs,
    r.metricsB.totalMs,
    r.metricsA.inputTokens,
    r.metricsB.inputTokens,
    runTotalCostUsd(r).toFixed(6),
    r.traceId,
  ]);

  return [header, ...rows].map((row) => row.map(csvEscape).join(",")).join("\n") + "\n";
}

function clampUnitScore(value: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  return Math.min(1, Math.max(0, value));
}

function buildSideEvalScore(evalScore: ParsedSideEval): SideEvalScore {
  const totalCitations = Math.max(0, Math.round(evalScore.totalCitations));
  const invalidIndices = evalScore.invalidIndices.filter((n) => Number.isInteger(n) && n >= 0);
  const invalidCitations = Math.max(0, Math.round(evalScore.invalidCitations));
  const syntaxAccuracy =
    totalCitations > 0
      ? clampUnitScore((totalCitations - Math.min(totalCitations, invalidCitations)) / totalCitations)
      : 1;

  return {
    faithfulness: clampUnitScore(evalScore.faithfulness),
    answer_relevancy: clampUnitScore(evalScore.answerRelevancy),
    citation_accuracy: clampUnitScore(evalScore.citationAccuracy),
    notes: evalScore.notes,
    abstained: evalScore.abstained,
    citation_check: {
      cited_indices: [],
      valid_indices: [],
      invalid_indices: invalidIndices,
      total_citations: totalCitations,
      has_citations: totalCitations > 0,
      syntax_accuracy: syntaxAccuracy,
    },
  };
}

export function buildBenchmarkReportPayload(
  dataset: ParsedResultsDataset,
  sideALabel: string,
  sideBLabel: string
): BenchmarkReportPayload {
  const runs: BenchmarkReportRunEntry[] = dataset.runs.map((run, idx) => {
    const evalResult: ArenaEvalResult | null =
      run.evalA && run.evalB && run.winner
        ? {
            side_a: buildSideEvalScore(run.evalA),
            side_b: buildSideEvalScore(run.evalB),
            winner: run.winner,
            reasoning: run.reasoning.trim() || "Evaluated benchmark run.",
            judge_model: (run.judgeModel || "unknown").slice(0, 128),
            eval_ms: Math.max(0, Number.isFinite(run.evalMs ?? 0) ? (run.evalMs ?? 0) : 0),
            used_fallback: run.usedFallback,
            fallback_reason: null,
            rubric: run.rubric,
          }
        : null;

    return {
      id: (run.runId || run.id || `run-${idx + 1}`).slice(0, 128),
      document_id: null,
      mode: run.mode,
      query: (run.query.trim() || "Untitled query").slice(0, 4000),
      suite_key: run.suiteKey ? run.suiteKey.slice(0, 160) : null,
      suite_label: run.suiteLabel ? run.suiteLabel.slice(0, 200) : null,
      index_a_id: run.indexAId ? run.indexAId.slice(0, 128) : null,
      index_b_id: run.indexBId ? run.indexBId.slice(0, 128) : null,
      model_a: (run.modelA || run.metricsA.model || "unknown").slice(0, 128),
      model_b: (run.modelB || run.metricsB.model || "unknown").slice(0, 128),
      retrieval_a: run.retrievalA,
      retrieval_b: run.retrievalB,
      response_a: run.responseA,
      response_b: run.responseB,
      metrics_a: {
        side: "a",
        model: run.metricsA.model || run.modelA || "unknown",
        ttft_ms: run.metricsA.ttftMs,
        total_ms: Math.max(0, Number.isFinite(run.metricsA.totalMs) ? run.metricsA.totalMs : 0),
        input_tokens: Math.max(0, Math.round(run.metricsA.inputTokens || 0)),
        output_tokens: Math.max(0, Math.round(run.metricsA.outputTokens || 0)),
        cost_usd: Math.max(0, Number.isFinite(run.metricsA.costUsd) ? run.metricsA.costUsd : 0),
        error: run.metricsA.error,
        finish_reason: null,
      },
      metrics_b: {
        side: "b",
        model: run.metricsB.model || run.modelB || "unknown",
        ttft_ms: run.metricsB.ttftMs,
        total_ms: Math.max(0, Number.isFinite(run.metricsB.totalMs) ? run.metricsB.totalMs : 0),
        input_tokens: Math.max(0, Math.round(run.metricsB.inputTokens || 0)),
        output_tokens: Math.max(0, Math.round(run.metricsB.outputTokens || 0)),
        cost_usd: Math.max(0, Number.isFinite(run.metricsB.costUsd) ? run.metricsB.costUsd : 0),
        error: run.metricsB.error,
        finish_reason: null,
      },
      eval_result: evalResult,
      config_a: run.configA,
      config_b: run.configB,
      langfuse_trace_id: run.traceId ? run.traceId.slice(0, 128) : null,
      langfuse_trace_url: run.langfuseTraceUrl,
      created_at: run.startTime ? run.startTime.slice(0, 64) : null,
      category: run.category ? run.category.slice(0, 64) : null,
      expect_abstention: run.isAbstentionProbe,
      expected_pages: run.expectedPages,
      expected_facts: run.expectedFacts,
    };
  });

  return {
    schema_version: 1,
    side_a_label: sideALabel.trim().slice(0, 160) || null,
    side_b_label: sideBLabel.trim().slice(0, 160) || null,
    runs,
  };
}
