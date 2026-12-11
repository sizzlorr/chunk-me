import { BarChart3 } from "lucide-react";
import type { ArenaRunRead } from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import { Tooltip } from "../ui/Tooltip";

interface SessionBenchmarksProps {
  runs: ArenaRunRead[];
}

interface BucketStats {
  label: string;
  trials: number;
  wins: number;
  ties: number;
  totalTtftMs: number;
  ttftCount: number;
  totalLatencyMs: number;
  totalCostUsd: number;
  faithfulnessSum: number;
  relevancySum: number;
  evalCount: number;
}

function getOrCreateBucket(map: Map<string, BucketStats>, label: string): BucketStats {
  const existing = map.get(label);
  if (existing) {
    return existing;
  }
  const created: BucketStats = {
    label,
    trials: 0,
    wins: 0,
    ties: 0,
    totalTtftMs: 0,
    ttftCount: 0,
    totalLatencyMs: 0,
    totalCostUsd: 0,
    faithfulnessSum: 0,
    relevancySum: 0,
    evalCount: 0,
  };
  map.set(label, created);
  return created;
}

export function SessionBenchmarks({ runs }: SessionBenchmarksProps) {
  if (runs.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-4 text-center text-sm text-slate-500">
        Run at least one Arena comparison to populate session benchmarks.
      </div>
    );
  }

  const modelStats = new Map<string, BucketStats>();
  let judgedCount = 0;

  for (const run of runs) {
    const bucketA = getOrCreateBucket(modelStats, run.model_a);
    const bucketB = getOrCreateBucket(modelStats, run.model_b);

    bucketA.trials += 1;
    bucketA.totalLatencyMs += run.metrics_a.total_ms;
    bucketA.totalCostUsd += run.metrics_a.cost_usd;
    if (run.metrics_a.ttft_ms !== null) {
      bucketA.totalTtftMs += run.metrics_a.ttft_ms;
      bucketA.ttftCount += 1;
    }

    bucketB.trials += 1;
    bucketB.totalLatencyMs += run.metrics_b.total_ms;
    bucketB.totalCostUsd += run.metrics_b.cost_usd;
    if (run.metrics_b.ttft_ms !== null) {
      bucketB.totalTtftMs += run.metrics_b.ttft_ms;
      bucketB.ttftCount += 1;
    }

    if (run.eval_result) {
      judgedCount += 1;
      bucketA.faithfulnessSum += run.eval_result.side_a.faithfulness;
      bucketA.relevancySum += run.eval_result.side_a.answer_relevancy;
      bucketA.evalCount += 1;

      bucketB.faithfulnessSum += run.eval_result.side_b.faithfulness;
      bucketB.relevancySum += run.eval_result.side_b.answer_relevancy;
      bucketB.evalCount += 1;

      if (run.eval_result.winner === "a") {
        bucketA.wins += 1;
      } else if (run.eval_result.winner === "b") {
        bucketB.wins += 1;
      } else {
        bucketA.ties += 1;
        bucketB.ties += 1;
      }
    }
  }

  const rows = Array.from(modelStats.values()).sort((a, b) => b.wins - a.wins || b.trials - a.trials);

  return (
    <div className="space-y-3">
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
        <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
          <span>Session Overview</span>
        </div>
        <div className="grid grid-cols-2 gap-2 text-xs">
          <Tooltip
            align="left"
            position="bottom"
            className="w-full"
            content="Number of comparisons loaded for this document in this session."
          >
            <div className="w-full cursor-help rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5 transition-colors hover:border-slate-700">
              <div className="text-slate-400">Loaded Runs</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-slate-100">
                {runs.length}
              </div>
            </div>
          </Tooltip>
          <Tooltip
            align="right"
            position="bottom"
            className="w-full"
            content="Comparisons that have already been graded by the AI judge."
          >
            <div className="w-full cursor-help rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5 transition-colors hover:border-slate-700">
              <div className="text-slate-400">Judged Runs</div>
              <div className="mt-0.5 font-mono text-sm font-semibold text-indigo-200">
                {judgedCount}
              </div>
            </div>
          </Tooltip>
        </div>
      </div>

      <ul className="space-y-2.5">
        {rows.map((row) => {
          const avgTtft = row.ttftCount > 0 ? Math.round(row.totalTtftMs / row.ttftCount) : null;
          const avgTotal = row.trials > 0 ? Math.round(row.totalLatencyMs / row.trials) : 0;
          const avgFaith =
            row.evalCount > 0 ? Math.round((row.faithfulnessSum / row.evalCount) * 100) : null;
          const avgRel =
            row.evalCount > 0 ? Math.round((row.relevancySum / row.evalCount) * 100) : null;

          return (
            <li
              key={row.label}
              className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-sm font-semibold text-slate-100">{row.label}</span>
                <Tooltip
                  align="right"
                  position="top"
                  content="Wins (W), ties (T), and total comparisons this model has run in this session."
                >
                  <span className="shrink-0 cursor-help rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-cyan-300 transition-colors hover:border-slate-600">
                    {row.wins}W · {row.ties}T ({row.trials})
                  </span>
                </Tooltip>
              </div>

              <div className="grid grid-cols-2 gap-1.5 font-mono text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  content="Average time until the answer starts appearing. Lower feels more responsive."
                >
                  <span className="cursor-help hover:text-slate-200">
                    Avg TTFT: {avgTtft !== null ? formatDurationMs(avgTtft) : "—"}
                  </span>
                </Tooltip>
                <Tooltip
                  align="right"
                  position="top"
                  content="Average time to finish writing a complete answer."
                >
                  <span className="cursor-help hover:text-slate-200">
                    Avg Total: {formatDurationMs(avgTotal)}
                  </span>
                </Tooltip>
                <Tooltip
                  align="left"
                  position="top"
                  content="Average accuracy score — how consistently this model sticks to facts from your document."
                >
                  <span className="cursor-help hover:text-slate-200">
                    Faithfulness: {avgFaith !== null ? `${avgFaith}%` : "—"}
                  </span>
                </Tooltip>
                <Tooltip
                  align="right"
                  position="top"
                  content="Average relevance score — how directly and completely this model answers your questions."
                >
                  <span className="cursor-help hover:text-slate-200">
                    Relevancy: {avgRel !== null ? `${avgRel}%` : "—"}
                  </span>
                </Tooltip>
              </div>
              <Tooltip
                align="left"
                position="top"
                content="Estimated total cost (USD) for this model across your loaded comparisons."
              >
                <span className="cursor-help font-mono text-xs text-emerald-300 hover:text-emerald-200">
                  Total Spend: ${row.totalCostUsd.toFixed(4)}
                </span>
              </Tooltip>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
