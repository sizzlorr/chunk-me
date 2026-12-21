import type { EvalRubric } from "../../../api/types";
import { computeFailureTaxonomyClient } from "./failureTaxonomy";
import {
  asRecord,
  parseBatchScorecardPayload,
  parseLangfuseRow,
  parseNativeBenchmarkPayload,
} from "./formatParsers";
import type {
  ParsedArenaResultRun,
  ParsedResultsDataset,
  ParsedSideEval,
  SuiteSummary,
} from "./types";

const KNOWN_STRATEGY_LABELS: Record<string, string> = {
  "53823564-8e4e-4a2e-b61e-eac916b4a9b6": "Recursive (fixed-window)",
  "125ad480-6a9a-4ad1-85ff-7fcac8468535": "Markdown Header",
};

function meanOf(values: number[]): number | null {
  if (values.length === 0) {
    return null;
  }
  return values.reduce((acc, val) => acc + val, 0) / values.length;
}

function passedAbstentionSide(ev: ParsedSideEval | null, rubric: EvalRubric): boolean {
  if (!ev || ev.faithfulness < 0.8) {
    return false;
  }
  return rubric === "abstention" ? ev.answerRelevancy >= 0.8 : ev.abstained === true;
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
    const parsed = parseNativeBenchmarkPayload(obj);
    return finalizeDataset(parsed.runs, sourceLabel, parsed.explicitSideA, parsed.explicitSideB);
  }
  if (obj && Array.isArray(obj.runs)) {
    const parsed = parseBatchScorecardPayload(obj);
    return finalizeDataset(parsed.runs, sourceLabel, parsed.explicitSideA, parsed.explicitSideB);
  }

  throw new Error(
    "Unsupported JSON format. Expected a ChunkMe Benchmark Report, Langfuse Arena export array, or Batch Scorecard JSON file."
  );
}
