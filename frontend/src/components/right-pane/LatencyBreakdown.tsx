import { Gauge } from "lucide-react";
import type { ArenaRunRead, RetrievalTelemetry } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";

interface LatencyBreakdownProps {
  run: ArenaRunRead;
}

function StageRow({
  label,
  valueMs,
  totalMs,
  colorClass,
}: {
  label: string;
  valueMs: number;
  totalMs: number;
  colorClass: string;
}) {
  const safeTotal = Math.max(1, totalMs);
  const widthPct = Math.min(100, Math.max(4, Math.round((valueMs / safeTotal) * 100)));
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <span className="text-slate-400">{label}</span>
        <span className="font-mono text-slate-200">{Math.round(valueMs)}ms</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-slate-800">
        <div className={`h-full ${colorClass}`} style={{ width: `${widthPct}%` }} />
      </div>
    </div>
  );
}

function RetrievalStageCard({
  heading,
  telemetry,
}: {
  heading: string;
  telemetry: RetrievalTelemetry;
}) {
  return (
    <div className="space-y-2 rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5">
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium text-slate-300">{heading}</span>
        <span className="font-mono text-cyan-300">{Math.round(telemetry.total_ms)}ms</span>
      </div>

      <StageRow
        label="Query Embed (768d)"
        valueMs={telemetry.embed_ms}
        totalMs={telemetry.total_ms}
        colorClass="bg-cyan-400"
      />
      <StageRow
        label="Postgres Hybrid RRF"
        valueMs={telemetry.db_search_ms}
        totalMs={telemetry.total_ms}
        colorClass="bg-indigo-400"
      />
      {telemetry.reranker_enabled && (
        <StageRow
          label="FlashRank Cross-Encoder"
          valueMs={telemetry.rerank_ms}
          totalMs={telemetry.total_ms}
          colorClass="bg-amber-400"
        />
      )}

      <Tooltip
        align="left"
        position="top"
        content="Candidate counts through each funnel stage: Dense vector top-k, Sparse FTS top-k, RRF fused unique rows, and final hydrated chunks."
      >
        <div className="cursor-help pt-1 font-mono text-[11px] text-slate-500">
          Dense {telemetry.dense_candidates} · Sparse {telemetry.sparse_candidates} → Fused{" "}
          {telemetry.fused_candidates} → Hydrated {telemetry.hydrated_candidates}
        </div>
      </Tooltip>
    </div>
  );
}

export function LatencyBreakdown({ run }: LatencyBreakdownProps) {
  const isStrategyMode = run.mode === "strategy_comparison" && run.retrieval_b !== null;
  const maxGenMs = Math.max(1, run.metrics_a.total_ms, run.metrics_b.total_ms);

  return (
    <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
      <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
        <Gauge className="h-3.5 w-3.5 text-cyan-400" />
        <span>Latency Waterfall</span>
      </div>

      {isStrategyMode && run.retrieval_b ? (
        <div className="space-y-2">
          <RetrievalStageCard
            heading={`Retrieval A · ${run.retrieval_a.telemetry.strategy}`}
            telemetry={run.retrieval_a.telemetry}
          />
          <RetrievalStageCard
            heading={`Retrieval B · ${run.retrieval_b.telemetry.strategy}`}
            telemetry={run.retrieval_b.telemetry}
          />
        </div>
      ) : (
        <RetrievalStageCard
          heading={`Shared Retrieval · ${run.retrieval_a.telemetry.strategy || "index"}`}
          telemetry={run.retrieval_a.telemetry}
        />
      )}

      <div className="space-y-2 rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5">
        <div className="text-xs font-medium text-slate-300">Generation Timing</div>
        <StageRow
          label={`Side A (${run.model_a}) · TTFT ${run.metrics_a.ttft_ms !== null ? `${Math.round(run.metrics_a.ttft_ms)}ms` : "—"}`}
          valueMs={run.metrics_a.total_ms}
          totalMs={maxGenMs}
          colorClass="bg-cyan-400"
        />
        <StageRow
          label={`Side B (${run.model_b}) · TTFT ${run.metrics_b.ttft_ms !== null ? `${Math.round(run.metrics_b.ttft_ms)}ms` : "—"}`}
          valueMs={run.metrics_b.total_ms}
          totalMs={maxGenMs}
          colorClass="bg-indigo-400"
        />
      </div>
    </div>
  );
}
