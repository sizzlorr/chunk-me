import { Award, BarChart3, Check, Copy, Download, X } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import type { ArenaMode, EvalRubric, SideEvalScore } from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import { copyText } from "../ui/CopyButton";
import type { BatchQueueItem, BatchRunnerStatus } from "./BatchRunnerPanel";

interface BatchScorecardProps {
  documentFilename: string;
  mode: ArenaMode;
  sideALabel: string;
  sideBLabel: string;
  items: BatchQueueItem[];
  batchStatus: BatchRunnerStatus;
  selectedRunId?: string | null;
  onSelectRun: (runId: string) => void;
  onOpenSaveReport?: () => void;
  onDismiss: () => void;
}

function countFactHits(response: string, facts: string[]): number {
  const lower = response.toLowerCase();
  return facts.filter((fact) => lower.includes(fact.toLowerCase())).length;
}

function mean(values: number[]): number | null {
  if (values.length === 0) {
    return null;
  }
  return values.reduce((sum, v) => sum + v, 0) / values.length;
}

function isAbstentionItem(item: BatchQueueItem): boolean {
  return Boolean(item.expectAbstention || item.run?.eval_result?.rubric === "abstention");
}

function passedAbstention(side: SideEvalScore, rubric?: EvalRubric): boolean {
  if (side.faithfulness < 0.8) {
    return false;
  }
  return rubric === "abstention" ? side.answer_relevancy >= 0.8 : side.abstained === true;
}

function pctLabel(value: number | null): string {
  return value === null ? "—" : `${Math.round(value * 100)}%`;
}

function msLabel(value: number | null): string {
  return value === null ? "—" : formatDurationMs(value);
}

export function BatchScorecard({
  documentFilename,
  mode,
  sideALabel,
  sideBLabel,
  items,
  batchStatus,
  selectedRunId = null,
  onSelectRun,
  onOpenSaveReport,
  onDismiss,
}: BatchScorecardProps) {
  const [copiedMd, setCopiedMd] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  const doneItems = useMemo(
    () => items.filter((item) => item.status === "done" && item.run !== undefined),
    [items]
  );

  const summary = useMemo(() => {
    let winsA = 0;
    let winsB = 0;
    let ties = 0;
    let answerableJudgedCount = 0;
    let abstentionCount = 0;
    let abstentionJudgedCount = 0;
    let abstentionPassA = 0;
    let abstentionPassB = 0;
    let totalCostUsd = 0;
    const ttftA: number[] = [];
    const ttftB: number[] = [];
    const latencyA: number[] = [];
    const latencyB: number[] = [];
    const faithA: number[] = [];
    const faithB: number[] = [];
    const relA: number[] = [];
    const relB: number[] = [];
    const citA: number[] = [];
    const citB: number[] = [];
    let totalFacts = 0;
    let hitsA = 0;
    let hitsB = 0;

    for (const item of doneItems) {
      const run = item.run!;
      const abstentionProbe = isAbstentionItem(item);
      if (abstentionProbe) {
        abstentionCount += 1;
      }
      const rerankCostA = run.retrieval_a.telemetry.rerank_cost_usd ?? 0;
      const rerankCostB = run.retrieval_b?.telemetry.rerank_cost_usd ?? 0;
      totalCostUsd += run.metrics_a.cost_usd + run.metrics_b.cost_usd + rerankCostA + rerankCostB;
      if (run.metrics_a.ttft_ms !== null && run.metrics_a.ttft_ms > 0) {
        ttftA.push(run.metrics_a.ttft_ms);
      }
      if (run.metrics_b.ttft_ms !== null && run.metrics_b.ttft_ms > 0) {
        ttftB.push(run.metrics_b.ttft_ms);
      }
      if (run.metrics_a.total_ms > 0) {
        latencyA.push(run.metrics_a.total_ms);
      }
      if (run.metrics_b.total_ms > 0) {
        latencyB.push(run.metrics_b.total_ms);
      }
      if (run.eval_result) {
        if (abstentionProbe) {
          abstentionJudgedCount += 1;
          if (passedAbstention(run.eval_result.side_a, run.eval_result.rubric)) {
            abstentionPassA += 1;
          }
          if (passedAbstention(run.eval_result.side_b, run.eval_result.rubric)) {
            abstentionPassB += 1;
          }
        } else {
          answerableJudgedCount += 1;
          if (run.eval_result.winner === "a") winsA += 1;
          else if (run.eval_result.winner === "b") winsB += 1;
          else ties += 1;

          faithA.push(run.eval_result.side_a.faithfulness);
          faithB.push(run.eval_result.side_b.faithfulness);
          relA.push(run.eval_result.side_a.answer_relevancy);
          relB.push(run.eval_result.side_b.answer_relevancy);
          citA.push(run.eval_result.side_a.citation_accuracy);
          citB.push(run.eval_result.side_b.citation_accuracy);
        }
      }
      if (item.expectedFacts.length > 0) {
        totalFacts += item.expectedFacts.length;
        hitsA += countFactHits(run.response_a, item.expectedFacts);
        hitsB += countFactHits(run.response_b, item.expectedFacts);
      }
    }

    return {
      winsA,
      winsB,
      ties,
      judgedCount: answerableJudgedCount + abstentionJudgedCount,
      answerableJudgedCount,
      abstentionCount,
      abstentionJudgedCount,
      abstentionPassA,
      abstentionPassB,
      totalCostUsd,
      avgTtftA: mean(ttftA),
      avgTtftB: mean(ttftB),
      avgLatencyA: mean(latencyA),
      avgLatencyB: mean(latencyB),
      avgFaithA: mean(faithA),
      avgFaithB: mean(faithB),
      avgRelA: mean(relA),
      avgRelB: mean(relB),
      avgCitA: mean(citA),
      avgCitB: mean(citB),
      totalFacts,
      factsPctA: totalFacts > 0 ? hitsA / totalFacts : null,
      factsPctB: totalFacts > 0 ? hitsB / totalFacts : null,
    };
  }, [doneItems]);

  if (doneItems.length === 0) {
    return null;
  }

  const modeLabel =
    mode === "model_comparison"
      ? "Model A vs B"
      : mode === "strategy_comparison"
        ? "Strategy A vs B"
        : "Pipeline Ablation";

  function buildMarkdownReport(): string {
    const lines = [
      `### Batch Evaluation Scorecard — ${documentFilename} (${modeLabel})`,
      `- **Side A:** ${sideALabel}`,
      `- **Side B:** ${sideBLabel}`,
      `- **Runs Completed:** ${doneItems.length} / ${items.length}`,
      summary.answerableJudgedCount > 0
        ? `- **Answerable Verdict:** Side A ${summary.winsA}W · Tie ${summary.ties} · Side B ${summary.winsB}W`
        : summary.judgedCount > 0
          ? "- **Answerable Verdict:** No answerable queries"
          : "- **Verdict:** Judge disabled",
      ...(summary.abstentionJudgedCount > 0
        ? [
            `- **Abstention Pass Rate (A / B):** ${summary.abstentionPassA}/${summary.abstentionJudgedCount} / ${summary.abstentionPassB}/${summary.abstentionJudgedCount}`,
          ]
        : []),
      `- **Avg TTFT (A / B):** ${msLabel(summary.avgTtftA)} / ${msLabel(summary.avgTtftB)}`,
      `- **Avg Latency (A / B):** ${msLabel(summary.avgLatencyA)} / ${msLabel(summary.avgLatencyB)}`,
      ...(summary.answerableJudgedCount > 0
        ? [
            `- **Avg Faithfulness (A / B):** ${pctLabel(summary.avgFaithA)} / ${pctLabel(summary.avgFaithB)}`,
            `- **Avg Relevancy (A / B):** ${pctLabel(summary.avgRelA)} / ${pctLabel(summary.avgRelB)}`,
            `- **Avg Citation Accuracy (A / B):** ${pctLabel(summary.avgCitA)} / ${pctLabel(summary.avgCitB)}`,
          ]
        : []),
      ...(summary.totalFacts > 0
        ? [
            `- **Expected Facts Coverage (A / B):** ${pctLabel(summary.factsPctA)} / ${pctLabel(summary.factsPctB)}`,
          ]
        : []),
      `- **Total Spend:** $${summary.totalCostUsd.toFixed(4)}`,
      "",
      "| # | Query | Verdict | Latency A / B | Facts A / B |",
      "| :--- | :--- | :--- | :--- | :--- |",
      ...items.map((item, idx) => {
        const run = item.run;
        if (!run) {
          return `| ${idx + 1} | ${item.query.replace(/\|/g, "\\|")} | ${item.status} | — | — |`;
        }
        const verdict = run.eval_result
          ? run.eval_result.winner === "a"
            ? "Side A"
            : run.eval_result.winner === "b"
              ? "Side B"
              : "Tie"
          : "No judge";
        const factsCell =
          item.expectedFacts.length > 0
            ? `${countFactHits(run.response_a, item.expectedFacts)}/${item.expectedFacts.length} · ${countFactHits(run.response_b, item.expectedFacts)}/${item.expectedFacts.length}`
            : "—";
        return `| ${idx + 1} | ${item.query.replace(/\|/g, "\\|")} | ${verdict} | ${msLabel(run.metrics_a.total_ms)} / ${msLabel(run.metrics_b.total_ms)} | ${factsCell} |`;
      }),
    ];
    return lines.join("\n");
  }

  async function handleCopyMarkdown() {
    const ok = await copyText(buildMarkdownReport());
    if (!ok) {
      return;
    }
    setCopiedMd(true);
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => {
      setCopiedMd(false);
      copyTimerRef.current = null;
    }, 1500);
  }

  function handleDownloadJson() {
    const payload = {
      document_filename: documentFilename,
      mode,
      side_a_label: sideALabel,
      side_b_label: sideBLabel,
      summary,
      runs: doneItems.map((item) => ({
        query: item.query,
        expected_facts: item.expectedFacts,
        expect_abstention: isAbstentionItem(item),
        run_id: item.run!.id,
        winner: item.run!.eval_result?.winner ?? null,
        rerank_cost_usd_a: item.run!.retrieval_a.telemetry.rerank_cost_usd ?? 0,
        rerank_cost_usd_b: item.run!.retrieval_b?.telemetry.rerank_cost_usd ?? 0,
        metrics_a: item.run!.metrics_a,
        metrics_b: item.run!.metrics_b,
        eval_result: item.run!.eval_result,
      })),
    };
    const slug = documentFilename.replace(/[^a-zA-Z0-9_-]+/g, "_").slice(0, 40) || "batch";
    const blob = new Blob([`${JSON.stringify(payload, null, 2)}\n`], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `batch-scorecard-${slug}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0 space-y-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <Award className="h-4 w-4 shrink-0 text-[var(--accent-primary)]" />
            <h3 className="font-sans text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
              Batch Summary Scorecard
            </h3>
            <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] tabular-nums text-[var(--text-secondary)]">
              {doneItems.length}/{items.length} ·{" "}
              <span className="font-sans">
                {batchStatus === "completed" ? "Complete" : batchStatus}
              </span>
            </span>
            <span className="rounded-full bg-[var(--accent-soft)] px-2 py-0.5 font-sans text-[11px] text-[var(--accent-primary)]">
              {modeLabel}
            </span>
          </div>
          <p className="flex items-center gap-2 truncate font-sans text-[11px] text-[var(--text-secondary)]">
            <span className="inline-flex min-w-0 items-center gap-1">
              <span aria-hidden="true" className="h-2 w-2 shrink-0 rounded-full bg-[var(--side-a)]" />
              <span className="truncate">A: {sideALabel}</span>
            </span>
            <span className="text-[var(--text-muted)]">·</span>
            <span className="inline-flex min-w-0 items-center gap-1">
              <span aria-hidden="true" className="h-2 w-2 shrink-0 rounded-full bg-[var(--side-b)]" />
              <span className="truncate">B: {sideBLabel}</span>
            </span>
          </p>
        </div>

        <div className="flex items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => void handleCopyMarkdown()}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1 text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            {copiedMd ? (
              <>
                <Check className="h-3 w-3 text-[var(--status-success)]" />
                <span className="text-[var(--status-success)]">Copied</span>
              </>
            ) : (
              <>
                <Copy className="h-3 w-3" />
                <span>Copy MD</span>
              </>
            )}
          </button>
          <button
            type="button"
            onClick={handleDownloadJson}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1 text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <Download className="h-3 w-3" />
            <span>Export JSON</span>
          </button>
          {onOpenSaveReport && (
            <button
              type="button"
              onClick={onOpenSaveReport}
              className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-[var(--accent-soft)] px-2.5 py-1 font-medium text-[var(--accent-primary)] transition hover:opacity-85"
            >
              <BarChart3 className="h-3 w-3" />
              <span>Save Report</span>
            </button>
          )}
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss batch scorecard"
            className="cursor-pointer rounded-lg p-1 text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-2.5 text-xs">
          <div className="font-sans text-[11px] text-[var(--text-muted)]">
            {summary.abstentionCount > 0 ? "Answerable (A · Tie · B)" : "Verdict (A · Tie · B)"}
          </div>
          <div className="mt-1 font-mono text-sm font-semibold tabular-nums text-[var(--text-primary)]">
            {summary.answerableJudgedCount > 0
              ? `${summary.winsA}W · ${summary.ties}T · ${summary.winsB}W`
              : summary.judgedCount > 0
                ? "Abstention only"
                : "No judge"}
          </div>
          {summary.abstentionJudgedCount > 0 && (
            <div className="mt-0.5 font-mono text-[11px] tabular-nums text-[var(--status-warning)]">
              Abstention: A {summary.abstentionPassA}/{summary.abstentionJudgedCount} · B{" "}
              {summary.abstentionPassB}/{summary.abstentionJudgedCount}
            </div>
          )}
        </div>
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-2.5 text-xs">
          <div className="font-sans text-[11px] text-[var(--text-muted)]">Avg Speed (A / B)</div>
          <div className="mt-1 font-mono text-xs font-medium tabular-nums text-[var(--text-primary)]">
            TTFT: {msLabel(summary.avgTtftA)} / {msLabel(summary.avgTtftB)}
          </div>
          <div className="font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
            Total: {msLabel(summary.avgLatencyA)} / {msLabel(summary.avgLatencyB)}
          </div>
        </div>
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-2.5 text-xs">
          <div className="font-sans text-[11px] text-[var(--text-muted)]">Judge Mean (A / B)</div>
          <div className="mt-1 font-mono text-xs font-medium tabular-nums text-[var(--text-primary)]">
            Faith: {pctLabel(summary.avgFaithA)} / {pctLabel(summary.avgFaithB)}
          </div>
          <div className="font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
            Relev: {pctLabel(summary.avgRelA)} / {pctLabel(summary.avgRelB)} · Cit:{" "}
            {pctLabel(summary.avgCitA)} / {pctLabel(summary.avgCitB)}
          </div>
        </div>
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-2.5 text-xs">
          <div className="font-sans text-[11px] text-[var(--text-muted)]">Total Spend</div>
          <div className="mt-1 font-mono text-sm font-semibold tabular-nums text-[var(--status-success)]">
            ${summary.totalCostUsd.toFixed(4)}
          </div>
          {summary.totalFacts > 0 && (
            <div className="font-mono text-[11px] tabular-nums text-[var(--text-secondary)]">
              Facts: {pctLabel(summary.factsPctA)} / {pctLabel(summary.factsPctB)}
            </div>
          )}
        </div>
      </div>

      <div className="max-h-48 overflow-y-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)]">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-[var(--border-subtle)] font-sans text-[11px] font-medium uppercase tracking-wider text-[var(--text-muted)]">
            <tr>
              <th className="px-2.5 py-1.5">#</th>
              <th className="px-2.5 py-1.5">Query (click to inspect)</th>
              <th className="px-2.5 py-1.5">Verdict</th>
              <th className="px-2.5 py-1.5">Latency (A / B)</th>
              {summary.totalFacts > 0 && <th className="px-2.5 py-1.5">Facts</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {items.map((item, idx) => {
              const run = item.run;
              const isSelected = Boolean(run && selectedRunId === run.id);
              const verdictText = run
                ? run.eval_result
                  ? run.eval_result.winner === "a"
                    ? "Side A wins"
                    : run.eval_result.winner === "b"
                      ? "Side B wins"
                      : "Tie"
                  : "No judge"
                : item.status;

              const verdictClasses =
                run?.eval_result?.winner === "a"
                  ? "text-[var(--side-a)]"
                  : run?.eval_result?.winner === "b"
                    ? "text-[var(--side-b)]"
                    : "text-[var(--text-muted)]";

              return (
                <tr
                  key={item.id}
                  onClick={() => {
                    if (run) {
                      onSelectRun(run.id);
                    }
                  }}
                  className={`${
                    run ? "cursor-pointer hover:bg-[var(--bg-hover)]" : "opacity-60"
                  } ${isSelected ? "bg-[var(--accent-soft)]" : ""}`}
                >
                  <td className="px-2.5 py-1.5 font-mono tabular-nums text-[var(--text-muted)]">
                    {idx + 1}
                  </td>
                  <td className="max-w-xs truncate px-2.5 py-1.5 text-[var(--text-primary)]">
                    {isAbstentionItem(item) && (
                      <span className="mr-1.5 rounded-full bg-[var(--status-warning-soft)] px-1.5 py-0.5 font-sans text-[10px] font-medium text-[var(--status-warning)]">
                        Abst
                      </span>
                    )}
                    {item.query}
                  </td>
                  <td className={`px-2.5 py-1.5 font-medium ${verdictClasses}`}>
                    {verdictText}
                  </td>
                  <td className="px-2.5 py-1.5 font-mono tabular-nums text-[var(--text-secondary)]">
                    {run
                      ? `${msLabel(run.metrics_a.total_ms)} / ${msLabel(run.metrics_b.total_ms)}`
                      : "—"}
                  </td>
                  {summary.totalFacts > 0 && (
                    <td className="px-2.5 py-1.5 font-mono tabular-nums text-[var(--text-secondary)]">
                      {run && item.expectedFacts.length > 0
                        ? `${countFactHits(run.response_a, item.expectedFacts)}/${item.expectedFacts.length} · ${countFactHits(run.response_b, item.expectedFacts)}/${item.expectedFacts.length}`
                        : "—"}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
