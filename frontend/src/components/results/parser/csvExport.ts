import type {
  ArenaEvalResult,
  BenchmarkReportPayload,
  BenchmarkReportRunEntry,
  SideEvalScore,
} from "../../../api/types";
import { runTotalCostUsd } from "./aggregate";
import type { ParsedArenaResultRun, ParsedResultsDataset, ParsedSideEval } from "./types";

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
