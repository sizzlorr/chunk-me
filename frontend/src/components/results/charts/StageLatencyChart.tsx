import { formatDurationMs } from "../../../utils/format";
import type { SuiteSummary } from "../parser/types";

export function StageLatencyChart({
  suites,
  sideALabel,
  sideBLabel,
}: {
  suites: SuiteSummary[];
  sideALabel: string;
  sideBLabel: string;
}) {
  const hasRetrievalStages = suites.some(
    (s) => s.avgEmbedMsA !== null || s.avgDbSearchMsA !== null || s.avgRerankMsA !== null
  );

  const stageRows = suites.flatMap((suite) => {
    const buildRow = (side: "A" | "B", label: string) => {
      const embed = (side === "A" ? suite.avgEmbedMsA : suite.avgEmbedMsB) ?? 0;
      const db = (side === "A" ? suite.avgDbSearchMsA : suite.avgDbSearchMsB) ?? 0;
      const rerank = (side === "A" ? suite.avgRerankMsA : suite.avgRerankMsB) ?? 0;
      const ttft = (side === "A" ? suite.avgTtftA : suite.avgTtftB) ?? 0;
      const tail = (side === "A" ? suite.avgGenTailMsA : suite.avgGenTailMsB) ?? 0;
      const sum = embed + db + rerank + ttft + tail;
      return {
        key: `${suite.suiteKey}-${side}`,
        suiteLabel: suite.suiteLabel,
        side,
        sideLabel: label,
        embed,
        db,
        rerank,
        ttft,
        tail,
        total: sum > 0 ? sum : side === "A" ? suite.avgTotalMsA : suite.avgTotalMsB,
      };
    };
    return [buildRow("A", sideALabel), buildRow("B", sideBLabel)];
  });

  const maxTotal = Math.max(1, ...stageRows.map((r) => r.total));

  return (
    <div className="flex flex-col rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-4 [box-shadow:var(--shadow-pane)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-[13px] font-medium text-[var(--text-secondary)]">
            Stage latency breakdown
          </h3>
          <p className="text-[11px] text-[var(--text-muted)]">
            {hasRetrievalStages
              ? "Stacked embed + DB RRF search + rerank + generation TTFT & tail per side"
              : "Generation TTFT + stream tail per side (retrieval telemetry unavailable in legacy JSON)"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5 text-[10px] text-[var(--text-secondary)]">
          {hasRetrievalStages && (
            <>
              <span className="inline-flex items-center gap-1">
                <span
                  className="h-2 w-2 rounded-sm"
                  style={{ backgroundColor: "var(--chart-series-4)" }}
                />
                <span>Embed</span>
              </span>
              <span className="inline-flex items-center gap-1">
                <span
                  className="h-2 w-2 rounded-sm"
                  style={{ backgroundColor: "var(--chart-series-3)" }}
                />
                <span>DB</span>
              </span>
              <span className="inline-flex items-center gap-1">
                <span
                  className="h-2 w-2 rounded-sm"
                  style={{ backgroundColor: "var(--chart-series-5)" }}
                />
                <span>Rerank</span>
              </span>
            </>
          )}
          <span className="inline-flex items-center gap-1">
            <span
              className="h-2 w-2 rounded-sm"
              style={{ backgroundColor: "var(--chart-series-1)" }}
            />
            <span>TTFT</span>
          </span>
          <span className="inline-flex items-center gap-1">
            <span
              className="h-2 w-2 rounded-sm"
              style={{ backgroundColor: "var(--chart-series-2)" }}
            />
            <span>Tail</span>
          </span>
        </div>
      </div>

      <div className="flex-1 space-y-2.5">
        {stageRows.map((row) => {
          const widthPct = (val: number) => `${Math.max(0, (val / maxTotal) * 100)}%`;
          return (
            <div
              key={row.key}
              className="space-y-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 text-xs"
            >
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span
                  className="truncate font-medium text-[var(--text-primary)]"
                  title={`${row.side} · ${row.sideLabel} · ${row.suiteLabel}`}
                >
                  <span
                    className={
                      row.side === "A" ? "text-[var(--side-a)]" : "text-[var(--side-b)]"
                    }
                  >
                    {row.side} · {row.sideLabel}
                  </span>
                  <span className="text-[var(--text-muted)]"> · {row.suiteLabel}</span>
                </span>
                <span className="shrink-0 font-mono text-[var(--text-secondary)]">
                  {formatDurationMs(row.total)}
                </span>
              </div>
              <div className="flex h-3 w-full overflow-hidden rounded-full bg-[var(--bg-surface-elevated)]">
                {row.embed > 0 && (
                  <div
                    style={{
                      width: widthPct(row.embed),
                      backgroundColor: "var(--chart-series-4)",
                    }}
                    title={`Embed: ${formatDurationMs(row.embed)}`}
                  />
                )}
                {row.db > 0 && (
                  <div
                    style={{
                      width: widthPct(row.db),
                      backgroundColor: "var(--chart-series-3)",
                    }}
                    title={`DB RRF Search: ${formatDurationMs(row.db)}`}
                  />
                )}
                {row.rerank > 0 && (
                  <div
                    style={{
                      width: widthPct(row.rerank),
                      backgroundColor: "var(--chart-series-5)",
                    }}
                    title={`Rerank: ${formatDurationMs(row.rerank)}`}
                  />
                )}
                {row.ttft > 0 && (
                  <div
                    style={{
                      width: widthPct(row.ttft),
                      backgroundColor: "var(--chart-series-1)",
                    }}
                    title={`Generation TTFT: ${formatDurationMs(row.ttft)}`}
                  />
                )}
                {row.tail > 0 && (
                  <div
                    style={{
                      width: widthPct(row.tail),
                      backgroundColor: "var(--chart-series-2)",
                    }}
                    title={`Generation Tail: ${formatDurationMs(row.tail)}`}
                  />
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
