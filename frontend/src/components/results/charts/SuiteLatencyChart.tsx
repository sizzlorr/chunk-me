import { useState } from "react";
import { formatDurationMs } from "../../../utils/format";
import type { SuiteSummary } from "../parser/types";

type SpeedMetricKey = "ttft" | "total_ms" | "input_tokens";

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
