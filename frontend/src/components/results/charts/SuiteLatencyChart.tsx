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
    <div className="flex flex-col rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-4 [box-shadow:var(--shadow-pane)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-[13px] font-medium text-[var(--text-secondary)]">
            Latency &amp; prompt token overhead
          </h3>
          <p className="text-[11px] text-[var(--text-muted)]">
            Compare TTFT, total generation time, and context size per strategy
          </p>
        </div>

        <div className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5 text-[11px]">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setMetric(tab.id)}
              className={`cursor-pointer rounded-full px-2.5 py-1 font-medium transition ${
                metric === tab.id
                  ? "bg-[var(--side-b-soft)] text-[var(--side-b)]"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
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
              className="space-y-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-[var(--text-primary)]">{suite.suiteLabel}</span>
                <span className="font-mono text-[11px] text-[var(--text-muted)]">
                  Cost: ${suite.totalCostUsd.toFixed(5)}
                </span>
              </div>

              <div className="space-y-1.5 pt-0.5">
                <div className="flex items-center gap-2">
                  <span
                    className="w-28 truncate text-[11px] text-[var(--side-a)]"
                    title={sideALabel}
                  >
                    A · {sideALabel}
                  </span>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-[var(--bg-surface-elevated)]">
                    <div
                      style={{ width: `${wA}%`, backgroundColor: "var(--side-a)" }}
                      className="h-full rounded-full transition-all"
                    />
                  </div>
                  <span className="w-16 text-right font-mono text-[11px] font-medium text-[var(--side-a)]">
                    {fmt(a)}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  <span
                    className="w-28 truncate text-[11px] text-[var(--side-b)]"
                    title={sideBLabel}
                  >
                    B · {sideBLabel}
                  </span>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-[var(--bg-surface-elevated)]">
                    <div
                      style={{ width: `${wB}%`, backgroundColor: "var(--side-b)" }}
                      className="h-full rounded-full transition-all"
                    />
                  </div>
                  <span className="w-16 text-right font-mono text-[11px] font-medium text-[var(--side-b)]">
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
