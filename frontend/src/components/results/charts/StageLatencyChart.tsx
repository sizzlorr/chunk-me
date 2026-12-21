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
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Stage Latency Breakdown
          </h3>
          <p className="text-[11px] text-slate-400">
            {hasRetrievalStages
              ? "Stacked embed + DB RRF search + rerank + generation TTFT & tail per side"
              : "Generation TTFT + stream tail per side (retrieval telemetry unavailable in legacy JSON)"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5 text-[10px] text-slate-300">
          {hasRetrievalStages && (
            <>
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-sm bg-amber-400" />
                <span>Embed</span>
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-sm bg-emerald-400" />
                <span>DB</span>
              </span>
              <span className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-sm bg-violet-400" />
                <span>Rerank</span>
              </span>
            </>
          )}
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-sm bg-cyan-400" />
            <span>TTFT</span>
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-sm bg-indigo-400" />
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
              className="space-y-1 rounded-xl border border-slate-800/80 bg-slate-950/60 p-2.5 text-xs"
            >
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span
                  className="truncate font-medium text-slate-200"
                  title={`${row.side} · ${row.sideLabel} · ${row.suiteLabel}`}
                >
                  <span className={row.side === "A" ? "text-cyan-300" : "text-indigo-300"}>
                    {row.side} · {row.sideLabel}
                  </span>
                  <span className="text-slate-500"> · {row.suiteLabel}</span>
                </span>
                <span className="shrink-0 font-mono text-slate-300">
                  {formatDurationMs(row.total)}
                </span>
              </div>
              <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-900">
                {row.embed > 0 && (
                  <div
                    style={{ width: widthPct(row.embed) }}
                    title={`Embed: ${formatDurationMs(row.embed)}`}
                    className="bg-amber-400/90"
                  />
                )}
                {row.db > 0 && (
                  <div
                    style={{ width: widthPct(row.db) }}
                    title={`DB RRF Search: ${formatDurationMs(row.db)}`}
                    className="bg-emerald-400/90"
                  />
                )}
                {row.rerank > 0 && (
                  <div
                    style={{ width: widthPct(row.rerank) }}
                    title={`Rerank: ${formatDurationMs(row.rerank)}`}
                    className="bg-violet-400/90"
                  />
                )}
                {row.ttft > 0 && (
                  <div
                    style={{ width: widthPct(row.ttft) }}
                    title={`Generation TTFT: ${formatDurationMs(row.ttft)}`}
                    className="bg-cyan-400/90"
                  />
                )}
                {row.tail > 0 && (
                  <div
                    style={{ width: widthPct(row.tail) }}
                    title={`Generation Tail: ${formatDurationMs(row.tail)}`}
                    className="bg-indigo-400/90"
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
