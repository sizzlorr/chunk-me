import { useState } from "react";
import { formatDurationMs } from "../../utils/format";
import {
  compositeScore,
  type ParsedArenaResultRun,
  type SuiteSummary,
} from "./parseResultsJson";

type QualityMetricKey = "relevancy" | "faithfulness" | "citation" | "composite";
type SpeedMetricKey = "ttft" | "total_ms" | "input_tokens";

function pct(value: number | null): number {
  return value === null ? 0 : Math.round(value * 1000) / 10;
}

function getQualityPair(
  suite: SuiteSummary,
  metric: QualityMetricKey
): { a: number | null; b: number | null } {
  switch (metric) {
    case "faithfulness":
      return { a: suite.avgFaithA, b: suite.avgFaithB };
    case "relevancy":
      return { a: suite.avgRelA, b: suite.avgRelB };
    case "citation":
      return { a: suite.avgCitA, b: suite.avgCitB };
    case "composite":
      return { a: suite.avgCompositeA, b: suite.avgCompositeB };
  }
}

export function SuiteQualityChart({
  suites,
  sideALabel,
  sideBLabel,
}: {
  suites: SuiteSummary[];
  sideALabel: string;
  sideBLabel: string;
}) {
  const [metric, setMetric] = useState<QualityMetricKey>("relevancy");
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const metricTabs: Array<{ id: QualityMetricKey; label: string }> = [
    { id: "relevancy", label: "Relevancy" },
    { id: "faithfulness", label: "Faithfulness" },
    { id: "citation", label: "Citations" },
    { id: "composite", label: "Composite" },
  ];

  const chartH = 210;
  const padTop = 22;
  const padBottom = 42;
  const padLeft = 36;
  const padRight = 16;
  const plotH = chartH - padTop - padBottom;
  const groupW = Math.max(130, Math.floor(540 / Math.max(1, suites.length)));
  const chartW = padLeft + padRight + suites.length * groupW;
  const barW = 30;
  const gap = 8;

  const hoveredSuite = hoveredIdx !== null ? suites[hoveredIdx] : null;
  const hoveredPair = hoveredSuite ? getQualityPair(hoveredSuite, metric) : null;

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Judge Score by Retrieval Suite
          </h3>
          <p className="text-[11px] text-slate-400">
            Mean percentage across queries per suite (0–100%)
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
          {metricTabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setMetric(tab.id)}
              className={`rounded-md px-2 py-1 font-medium transition ${
                metric === tab.id
                  ? "bg-cyan-500/20 text-cyan-200"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      <div className="w-full overflow-x-auto">
        <svg
          viewBox={`0 0 ${chartW} ${chartH}`}
          className="h-56 w-full min-w-[420px]"
          role="img"
          aria-label="Judge Score by Retrieval Suite grouped bar chart"
        >
          {[0, 25, 50, 75, 100].map((tick) => {
            const y = padTop + plotH * (1 - tick / 100);
            return (
              <g key={tick}>
                <line
                  x1={padLeft}
                  y1={y}
                  x2={chartW - padRight}
                  y2={y}
                  stroke="rgba(51,65,85,0.55)"
                  strokeDasharray={tick === 0 ? undefined : "3 3"}
                />
                <text
                  x={padLeft - 6}
                  y={y + 3}
                  textAnchor="end"
                  fill="#94a3b8"
                  fontSize="10"
                  fontFamily="ui-monospace, monospace"
                >
                  {tick}%
                </text>
              </g>
            );
          })}

          {suites.map((suite, idx) => {
            const pair = getQualityPair(suite, metric);
            const valA = pct(pair.a);
            const valB = pct(pair.b);
            const hA = (valA / 100) * plotH;
            const hB = (valB / 100) * plotH;
            const cx = padLeft + idx * groupW + groupW / 2;
            const xA = cx - barW - gap / 2;
            const xB = cx + gap / 2;
            const yA = padTop + plotH - hA;
            const yB = padTop + plotH - hB;
            const isHovered = hoveredIdx === idx;

            return (
              <g
                key={suite.suiteKey}
                onMouseEnter={() => setHoveredIdx(idx)}
                onMouseLeave={() => setHoveredIdx(null)}
                className="cursor-pointer"
              >
                <rect
                  x={cx - groupW / 2 + 6}
                  y={padTop - 8}
                  width={groupW - 12}
                  height={plotH + 14}
                  rx="8"
                  fill={isHovered ? "rgba(30,41,59,0.55)" : "transparent"}
                />
                <rect
                  x={xA}
                  y={yA}
                  width={barW}
                  height={Math.max(2, hA)}
                  rx="4"
                  fill="#22d3ee"
                  fillOpacity={isHovered ? 1 : 0.88}
                />
                <text
                  x={xA + barW / 2}
                  y={yA - 5}
                  textAnchor="middle"
                  fill="#67e8f9"
                  fontSize="10"
                  fontWeight="600"
                  fontFamily="ui-monospace, monospace"
                >
                  {pair.a === null ? "—" : `${valA.toFixed(1)}%`}
                </text>

                <rect
                  x={xB}
                  y={yB}
                  width={barW}
                  height={Math.max(2, hB)}
                  rx="4"
                  fill="#818cf8"
                  fillOpacity={isHovered ? 1 : 0.88}
                />
                <text
                  x={xB + barW / 2}
                  y={yB - 5}
                  textAnchor="middle"
                  fill="#a5b4fc"
                  fontSize="10"
                  fontWeight="600"
                  fontFamily="ui-monospace, monospace"
                >
                  {pair.b === null ? "—" : `${valB.toFixed(1)}%`}
                </text>

                <text
                  x={cx}
                  y={padTop + plotH + 18}
                  textAnchor="middle"
                  fill="#e2e8f0"
                  fontSize="11"
                  fontWeight="500"
                >
                  {suite.suiteLabel}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2.5 text-[11px]">
        <div className="flex items-center gap-4">
          <span className="inline-flex items-center gap-1.5 text-cyan-200">
            <span className="h-2.5 w-2.5 rounded-sm bg-cyan-400" />
            <span>A: {sideALabel}</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-indigo-200">
            <span className="h-2.5 w-2.5 rounded-sm bg-indigo-400" />
            <span>B: {sideBLabel}</span>
          </span>
        </div>

        {hoveredSuite && hoveredPair && hoveredPair.a !== null && hoveredPair.b !== null ? (
          <span className="font-mono text-slate-300">
            {hoveredSuite.suiteLabel}: Δ ={" "}
            <strong
              className={
                hoveredPair.b > hoveredPair.a
                  ? "text-indigo-300"
                  : hoveredPair.a > hoveredPair.b
                    ? "text-cyan-300"
                    : "text-slate-300"
              }
            >
              {hoveredPair.b === hoveredPair.a
                ? "0.0%"
                : hoveredPair.b > hoveredPair.a
                  ? `+${((hoveredPair.b - hoveredPair.a) * 100).toFixed(1)}% B`
                  : `+${((hoveredPair.a - hoveredPair.b) * 100).toFixed(1)}% A`}
            </strong>
          </span>
        ) : (
          <span className="text-slate-500">Hover a suite group for delta</span>
        )}
      </div>
    </div>
  );
}

export function SuiteVerdictChart({
  suites,
  sideALabel,
  sideBLabel,
}: {
  suites: SuiteSummary[];
  sideALabel: string;
  sideBLabel: string;
}) {
  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Win / Tie / Loss Split by Suite
          </h3>
          <p className="text-[11px] text-slate-400">
            Head-to-head LLM Judge outcome distribution across each 10-query suite
          </p>
        </div>

        <div className="flex items-center gap-3 text-[11px]">
          <span className="inline-flex items-center gap-1 text-cyan-200">
            <span className="h-2 w-2 rounded-full bg-cyan-400" />
            <span>A Wins</span>
          </span>
          <span className="inline-flex items-center gap-1 text-slate-300">
            <span className="h-2 w-2 rounded-full bg-slate-600" />
            <span>Tie</span>
          </span>
          <span className="inline-flex items-center gap-1 text-indigo-200">
            <span className="h-2 w-2 rounded-full bg-indigo-400" />
            <span>B Wins</span>
          </span>
        </div>
      </div>

      <div className="flex-1 space-y-3">
        {suites.map((suite) => {
          const total = Math.max(1, suite.winsA + suite.ties + suite.winsB);
          const pctA = (suite.winsA / total) * 100;
          const pctT = (suite.ties / total) * 100;
          const pctB = (suite.winsB / total) * 100;

          return (
            <div
              key={suite.suiteKey}
              className="space-y-1.5 rounded-xl border border-slate-800/80 bg-slate-950/60 p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-medium text-slate-100">{suite.suiteLabel}</span>
                <span className="font-mono text-[11px] text-slate-300">
                  <span className="text-cyan-300">{suite.winsA}W</span>
                  {" · "}
                  <span className="text-slate-400">{suite.ties}T</span>
                  {" · "}
                  <span className="text-indigo-300">{suite.winsB}W</span>
                </span>
              </div>

              <div className="flex h-4 w-full overflow-hidden rounded-full bg-slate-900 ring-1 ring-slate-800">
                {pctA > 0 && (
                  <div
                    style={{ width: `${pctA}%` }}
                    title={`${sideALabel}: ${suite.winsA} wins (${Math.round(pctA)}%)`}
                    className="flex items-center justify-center bg-cyan-400/90 font-mono text-[10px] font-bold text-slate-950 transition-all"
                  >
                    {pctA >= 12 ? suite.winsA : ""}
                  </div>
                )}
                {pctT > 0 && (
                  <div
                    style={{ width: `${pctT}%` }}
                    title={`Ties: ${suite.ties} (${Math.round(pctT)}%)`}
                    className="flex items-center justify-center bg-slate-700 font-mono text-[10px] font-semibold text-slate-200 transition-all"
                  >
                    {pctT >= 12 ? suite.ties : ""}
                  </div>
                )}
                {pctB > 0 && (
                  <div
                    style={{ width: `${pctB}%` }}
                    title={`${sideBLabel}: ${suite.winsB} wins (${Math.round(pctB)}%)`}
                    className="flex items-center justify-center bg-indigo-400/90 font-mono text-[10px] font-bold text-slate-950 transition-all"
                  >
                    {pctB >= 12 ? suite.winsB : ""}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function SuiteLatencyChart({
  suites,
  sideALabel,
  sideBLabel,
}: {
  suites: SuiteSummary[];
  sideALabel: string;
  sideBLabel: string;
}) {
  const [metric, setMetric] = useState<SpeedMetricKey>("ttft");

  const tabs: Array<{ id: SpeedMetricKey; label: string }> = [
    { id: "ttft", label: "Avg TTFT" },
    { id: "total_ms", label: "Avg Latency" },
    { id: "input_tokens", label: "Input Tokens" },
  ];

  const getPair = (suite: SuiteSummary): { a: number; b: number; fmt: (v: number) => string } => {
    if (metric === "ttft") {
      return {
        a: suite.avgTtftA ?? 0,
        b: suite.avgTtftB ?? 0,
        fmt: (v) => formatDurationMs(v),
      };
    }
    if (metric === "total_ms") {
      return {
        a: suite.avgTotalMsA,
        b: suite.avgTotalMsB,
        fmt: (v) => formatDurationMs(v),
      };
    }
    return {
      a: suite.avgInputTokensA,
      b: suite.avgInputTokensB,
      fmt: (v) => `${Math.round(v)}t`,
    };
  };

  const maxValue = Math.max(
    1,
    ...suites.flatMap((suite) => {
      const pair = getPair(suite);
      return [pair.a, pair.b];
    })
  );

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Latency &amp; Prompt Token Overhead
          </h3>
          <p className="text-[11px] text-slate-400">
            Compare TTFT, total generation time, and context size per strategy
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setMetric(tab.id)}
              className={`rounded-md px-2 py-1 font-medium transition ${
                metric === tab.id
                  ? "bg-indigo-500/20 text-indigo-200"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 space-y-3">
        {suites.map((suite) => {
          const { a, b, fmt } = getPair(suite);
          const wA = Math.max(4, (a / maxValue) * 100);
          const wB = Math.max(4, (b / maxValue) * 100);

          return (
            <div
              key={suite.suiteKey}
              className="space-y-1.5 rounded-xl border border-slate-800/80 bg-slate-950/60 p-3 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-slate-100">{suite.suiteLabel}</span>
                <span className="font-mono text-[11px] text-slate-400">
                  Cost: ${suite.totalCostUsd.toFixed(5)}
                </span>
              </div>

              <div className="space-y-1.5 pt-0.5">
                <div className="flex items-center gap-2">
                  <span className="w-28 truncate text-[11px] text-cyan-300" title={sideALabel}>
                    A · {sideALabel}
                  </span>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-900">
                    <div
                      style={{ width: `${wA}%` }}
                      className="h-full rounded-full bg-cyan-400/90 transition-all"
                    />
                  </div>
                  <span className="w-16 text-right font-mono text-[11px] font-medium text-cyan-200">
                    {fmt(a)}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  <span className="w-28 truncate text-[11px] text-indigo-300" title={sideBLabel}>
                    B · {sideBLabel}
                  </span>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-900">
                    <div
                      style={{ width: `${wB}%` }}
                      className="h-full rounded-full bg-indigo-400/90 transition-all"
                    />
                  </div>
                  <span className="w-16 text-right font-mono text-[11px] font-medium text-indigo-200">
                    {fmt(b)}
                  </span>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function QuerySuiteHeatmap({
  queries,
  suites,
  runs,
  selectedRunId,
  onSelectRun,
}: {
  queries: string[];
  suites: SuiteSummary[];
  runs: ParsedArenaResultRun[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
}) {
  const cellLookup = new Map<string, ParsedArenaResultRun>();
  for (const run of runs) {
    cellLookup.set(`${run.query}::${run.suiteKey}`, run);
  }

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Query × Suite Verdict Matrix
          </h3>
          <p className="text-[11px] text-slate-400">
            Click any cell to inspect full Side A vs Side B answers, scores, and Judge reasoning
          </p>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-800 text-[11px] text-slate-400">
              <th className="py-2 pr-3 font-medium">Question ({queries.length})</th>
              {suites.map((suite) => (
                <th key={suite.suiteKey} className="whitespace-nowrap px-2 py-2 text-center font-medium">
                  {suite.suiteLabel}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {queries.map((query, idx) => (
              <tr key={query} className="hover:bg-slate-800/30">
                <td className="max-w-xs py-2 pr-3 text-slate-200">
                  <div className="flex items-start gap-1.5">
                    <span className="shrink-0 font-mono text-[10px] text-slate-500">
                      Q{idx + 1}
                    </span>
                    <span className="line-clamp-2 leading-snug" title={query}>
                      {query}
                    </span>
                  </div>
                </td>
                {suites.map((suite) => {
                  const run = cellLookup.get(`${query}::${suite.suiteKey}`);
                  if (!run) {
                    return (
                      <td key={suite.suiteKey} className="px-2 py-1.5 text-center text-slate-600">
                        —
                      </td>
                    );
                  }
                  const relA = run.evalA ? Math.round(run.evalA.answerRelevancy * 100) : null;
                  const relB = run.evalB ? Math.round(run.evalB.answerRelevancy * 100) : null;
                  const compA = compositeScore(run.evalA);
                  const compB = compositeScore(run.evalB);
                  const isSelected = selectedRunId === run.id;

                  const cellTone =
                    run.winner === "a"
                      ? "border-cyan-500/45 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/25"
                      : run.winner === "b"
                        ? "border-indigo-500/45 bg-indigo-500/15 text-indigo-200 hover:bg-indigo-500/25"
                        : "border-slate-700/80 bg-slate-950/70 text-slate-300 hover:border-slate-500";

                  return (
                    <td key={suite.suiteKey} className="px-1.5 py-1.5 text-center">
                      <button
                        type="button"
                        onClick={() => onSelectRun(run.id)}
                        title={`Rel: A ${relA ?? "—"}% vs B ${relB ?? "—"}% | Composite: A ${
                          compA !== null ? Math.round(compA * 100) : "—"
                        }% vs B ${compB !== null ? Math.round(compB * 100) : "—"}%`}
                        className={`inline-flex w-full min-w-[92px] flex-col items-center rounded-lg border px-2 py-1 transition ${cellTone} ${
                          isSelected ? "ring-2 ring-cyan-400/70" : ""
                        }`}
                      >
                        <span className="font-mono text-[10px] font-bold uppercase">
                          {run.winner === "a"
                            ? "Side A"
                            : run.winner === "b"
                              ? "Side B"
                              : run.winner === "tie"
                                ? "Tie"
                                : "Done"}
                        </span>
                        <span className="font-mono text-[10px] opacity-85">
                          {relA ?? "—"}% / {relB ?? "—"}%
                        </span>
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
