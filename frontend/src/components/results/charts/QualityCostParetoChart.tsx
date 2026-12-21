import { useState } from "react";
import type { SuiteSummary } from "../parser/types";
import { SVG_MONO_FONT } from "./chartHelpers";

interface ParetoPoint {
  id: string;
  side: "a" | "b";
  label: string;
  suiteLabel: string;
  costUsd: number;
  scorePct: number;
}

export function QualityCostParetoChart({
  suites,
  sideALabel,
  sideBLabel,
}: {
  suites: SuiteSummary[];
  sideALabel: string;
  sideBLabel: string;
}) {
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const points: ParetoPoint[] = [];
  for (const suite of suites) {
    if (suite.avgCompositeA !== null) {
      points.push({
        id: `${suite.suiteKey}-a`,
        side: "a",
        label: sideALabel,
        suiteLabel: suite.suiteLabel,
        costUsd: suite.totalCostUsdA,
        scorePct: Math.round(suite.avgCompositeA * 1000) / 10,
      });
    }
    if (suite.avgCompositeB !== null) {
      points.push({
        id: `${suite.suiteKey}-b`,
        side: "b",
        label: sideBLabel,
        suiteLabel: suite.suiteLabel,
        costUsd: suite.totalCostUsdB,
        scorePct: Math.round(suite.avgCompositeB * 1000) / 10,
      });
    }
  }

  const maxCost = Math.max(0.0001, ...points.map((p) => p.costUsd * 1.12));
  const chartW = 540;
  const chartH = 226;
  const padTop = 18;
  const padBottom = 38;
  const padLeft = 46;
  const padRight = 24;
  const plotW = chartW - padLeft - padRight;
  const plotH = chartH - padTop - padBottom;
  const hovered = points.find((p) => p.id === hoveredId) ?? null;

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Quality vs Cost Pareto
          </h3>
          <p className="text-[11px] text-slate-400">
            Answerable composite score vs total side USD spend (generation + LLM reranking)
          </p>
        </div>
        <div className="flex items-center gap-3 text-[11px]">
          <span className="inline-flex items-center gap-1.5 text-cyan-200">
            <span className="h-2.5 w-2.5 rounded-full bg-cyan-400" />
            <span>A: {sideALabel}</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-indigo-200">
            <span className="h-2.5 w-2.5 rotate-45 rounded-xs bg-indigo-400" />
            <span>B: {sideBLabel}</span>
          </span>
        </div>
      </div>

      {points.length === 0 ? (
        <div className="flex flex-1 items-center justify-center py-10 text-xs text-slate-500">
          No judged answerable runs available to plot Pareto frontier.
        </div>
      ) : (
        <div className="w-full overflow-x-auto">
          <svg
            viewBox={`0 0 ${chartW} ${chartH}`}
            className="h-56 w-full min-w-[400px]"
            role="img"
            aria-label="Quality vs Cost Pareto scatter plot"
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

            {[0, 0.5, 1].map((frac) => {
              const x = padLeft + plotW * frac;
              const val = maxCost * frac;
              return (
                <text
                  key={frac}
                  x={x}
                  y={chartH - 10}
                  textAnchor={frac === 0 ? "start" : frac === 1 ? "end" : "middle"}
                  fill="#94a3b8"
                  fontSize="11"
                  fontFamily={SVG_MONO_FONT}
                >
                  ${val.toFixed(4)}
                </text>
              );
            })}

            {points.map((pt) => {
              const x = padLeft + (pt.costUsd / maxCost) * plotW;
              const y = padTop + plotH * (1 - pt.scorePct / 100);
              const active = hoveredId === pt.id;
              return (
                <g
                  key={pt.id}
                  onMouseEnter={() => setHoveredId(pt.id)}
                  onMouseLeave={() => setHoveredId(null)}
                  className="cursor-pointer"
                >
                  {pt.side === "a" ? (
                    <circle
                      cx={x}
                      cy={y}
                      r={active ? 7 : 5.5}
                      fill="#22d3ee"
                      stroke="#0f172a"
                      strokeWidth="1.5"
                    />
                  ) : (
                    <polygon
                      points={`${x},${y - (active ? 7.5 : 6)} ${x + (active ? 7.5 : 6)},${y} ${x},${y + (active ? 7.5 : 6)} ${x - (active ? 7.5 : 6)},${y}`}
                      fill="#818cf8"
                      stroke="#0f172a"
                      strokeWidth="1.5"
                    />
                  )}
                </g>
              );
            })}
          </svg>
        </div>
      )}

      <div className="mt-2 border-t border-slate-800/80 pt-2 text-[11px] text-slate-400">
        {hovered ? (
          <span className="font-mono text-slate-200">
            {hovered.side.toUpperCase()} · {hovered.label} ({hovered.suiteLabel}):{" "}
            <strong className="text-cyan-300">{hovered.scorePct.toFixed(1)}%</strong> @{" "}
            <strong className="text-emerald-300">${hovered.costUsd.toFixed(5)}</strong>
          </span>
        ) : (
          <span>Top-left represents higher answer quality at lower USD spend</span>
        )}
      </div>
    </div>
  );
}
