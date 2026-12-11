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
  tooltip,
  tooltipAlign = "left",
  tooltipPosition = "top",
}: {
  label: string;
  valueMs: number;
  totalMs: number;
  colorClass: string;
  tooltip?: string;
  tooltipAlign?: "left" | "center" | "right";
  tooltipPosition?: "top" | "bottom";
}) {
  const safeTotal = Math.max(1, totalMs);
  const widthPct = Math.min(100, Math.max(4, Math.round((valueMs / safeTotal) * 100)));
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2 text-xs">
        {tooltip ? (
          <Tooltip align={tooltipAlign} position={tooltipPosition} content={tooltip}>
            <span className="cursor-help text-slate-400 transition-colors hover:text-slate-200">
              {label}
            </span>
          </Tooltip>
        ) : (
          <span className="text-slate-400">{label}</span>
        )}
        <span className="shrink-0 font-mono text-slate-200">{Math.round(valueMs)}ms</span>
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
        <Tooltip
          align="right"
          position="bottom"
          content="Total end-to-end retrieval latency across query embedding, PostgreSQL hybrid search, and optional reranking."
        >
          <span className="cursor-help font-mono text-cyan-300 transition-colors hover:text-cyan-200">
            {Math.round(telemetry.total_ms)}ms
          </span>
        </Tooltip>
      </div>

      <StageRow
        label="Query Embed (768d)"
        valueMs={telemetry.embed_ms}
        totalMs={telemetry.total_ms}
        colorClass="bg-cyan-400"
        tooltip="Time spent generating (or loading from Redis cache) the 768-dimensional Gemini embedding vector for your query."
        tooltipAlign="left"
        tooltipPosition="top"
      />
      <StageRow
        label="Postgres Hybrid RRF"
        valueMs={telemetry.db_search_ms}
        totalMs={telemetry.total_ms}
        colorClass="bg-indigo-400"
        tooltip="Time spent running PostgreSQL pgvector dense cosine search + GIN full-text sparse search fused via Reciprocal Rank Fusion."
        tooltipAlign="left"
        tooltipPosition="top"
      />
      {telemetry.reranker_enabled && (
        <StageRow
          label="FlashRank Cross-Encoder"
          valueMs={telemetry.rerank_ms}
          totalMs={telemetry.total_ms}
          colorClass="bg-amber-400"
          tooltip="Time spent rescoring fused candidates with the local ONNX ms-marco-MiniLM-L-12-v2 cross-encoder reranker."
          tooltipAlign="left"
          tooltipPosition="top"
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
        <Tooltip
          align="left"
          position="bottom"
          content="Wall-clock timing breakdown of each retrieval stage and parallel LLM generation side for the selected Arena run."
        >
          <span className="cursor-help transition-colors hover:text-white">
            Latency Waterfall
          </span>
        </Tooltip>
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
        <Tooltip
          align="left"
          position="top"
          content="Parallel streaming generation latency for Side A and Side B. Bars are scaled relative to the slower side."
        >
          <div className="cursor-help text-xs font-medium text-slate-300 transition-colors hover:text-white">
            Generation Timing
          </div>
        </Tooltip>
        <StageRow
          label={`Side A (${run.model_a}) · TTFT ${run.metrics_a.ttft_ms !== null ? `${Math.round(run.metrics_a.ttft_ms)}ms` : "—"}`}
          valueMs={run.metrics_a.total_ms}
          totalMs={maxGenMs}
          colorClass="bg-cyan-400"
          tooltip="TTFT is Time to First Token (stream responsiveness); the right-hand value is total streaming time until completion."
          tooltipAlign="left"
          tooltipPosition="top"
        />
        <StageRow
          label={`Side B (${run.model_b}) · TTFT ${run.metrics_b.ttft_ms !== null ? `${Math.round(run.metrics_b.ttft_ms)}ms` : "—"}`}
          valueMs={run.metrics_b.total_ms}
          totalMs={maxGenMs}
          colorClass="bg-indigo-400"
          tooltip="TTFT is Time to First Token (stream responsiveness); the right-hand value is total streaming time until completion."
          tooltipAlign="left"
          tooltipPosition="top"
        />
      </div>
    </div>
  );
}
