import { useState } from "react";
import type { SuiteSummary } from "../parser/types";
import { pct, SVG_MONO_FONT, SVG_SANS_FONT, wrapAxisLabel } from "./chartHelpers";

type QualityMetricKey = "relevancy" | "faithfulness" | "citation" | "composite";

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

  const chartH = 232;
  const padTop = 24;
  const padBottom = 56;
  const padLeft = 42;
  const padRight = 20;
  const plotH = chartH - padTop - padBottom;
  const groupW = Math.max(150, Math.floor(540 / Math.max(1, suites.length)));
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
          className="h-60 w-full min-w-[440px]"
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
                  fontSize="11"
                  fontFamily={SVG_MONO_FONT}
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
            const maxChars = Math.max(16, Math.floor((groupW - 20) / 6.4));
            const labelLines = wrapAxisLabel(suite.suiteLabel, maxChars, 2);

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
                  fontSize="10.5"
                  fontWeight="600"
                  fontFamily={SVG_MONO_FONT}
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
                  fontSize="10.5"
                  fontWeight="600"
                  fontFamily={SVG_MONO_FONT}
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
                  fontFamily={SVG_SANS_FONT}
                >
                  <title>{suite.suiteLabel}</title>
                  {labelLines.map((line, lineIdx) => (
                    <tspan key={lineIdx} x={cx} dy={lineIdx === 0 ? 0 : 14}>
                      {line}
                    </tspan>
                  ))}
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
          <span className="font-mono text-slate-300" title={hoveredSuite.suiteLabel}>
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
