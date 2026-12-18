import type { ArenaMode, EvalRubric } from "../../api/types";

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
  avgInputTokensA: number;
  avgInputTokensB: number;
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
    ? citationCheck.invalid_indices
    : [];
  return {
    faithfulness: numVal(raw.faithfulness, 0),
    answerRelevancy: numVal(raw.answer_relevancy, 0),
    citationAccuracy: numVal(raw.citation_accuracy, 0),
    notes: strVal(raw.notes, ""),
    totalCitations: numVal(citationCheck?.total_citations, 0),
    invalidCitations: invalidList.length,
    abstained: typeof raw.abstained === "boolean" ? raw.abstained : null,
  };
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

  return {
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
  };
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

    runs.push({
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
      responseA: "",
      responseB: "",
      metricsA,
      metricsB,
      rerankCostUsdA: numVal(rec.rerank_cost_usd_a, 0),
      rerankCostUsdB: numVal(rec.rerank_cost_usd_b, 0),
      evalA: parseSideEval(asRecord(evalRaw?.side_a)),
      evalB: parseSideEval(asRecord(evalRaw?.side_b)),
    });
  });

  if (runs.length === 0) {
    throw new Error("No valid Arena runs were found in this JSON file.");
  }

  return finalizeDataset(runs, sourceLabel, sideALabel, sideBLabel);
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
  const inTokA: number[] = [];
  const inTokB: number[] = [];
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
    if (run.metricsA.totalMs > 0) totalMsA.push(run.metricsA.totalMs);
    if (run.metricsB.totalMs > 0) totalMsB.push(run.metricsB.totalMs);
    inTokA.push(run.metricsA.inputTokens);
    inTokB.push(run.metricsB.inputTokens);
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
    avgInputTokensA: meanOf(inTokA) ?? 0,
    avgInputTokensB: meanOf(inTokB) ?? 0,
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
  if (obj && Array.isArray(obj.runs)) {
    return parseBatchScorecardPayload(obj, sourceLabel);
  }

  throw new Error(
    "Unsupported JSON format. Expected a Langfuse Arena export array or a ChunkMe Batch Scorecard JSON file."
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
