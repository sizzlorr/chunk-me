import { ChevronDown, Gauge } from "lucide-react";
import { useState } from "react";
import type { ArenaRunRead, RetrievalTelemetry } from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import { formatRerankerModelShort, formatRetrievalModeShort } from "../../utils/pipelineConfig";
import { Tooltip } from "../ui/Tooltip";

interface LatencyBreakdownProps {
  run: ArenaRunRead;
  strategyNameA?: string;
  strategyNameB?: string;
}

interface SpeedBadge {
  text: string;
  classes: string;
  fasterSide: "a" | "b" | null;
}

function formatSpeedBadge(
  valA: number | null,
  valB: number | null,
  failedA = false,
  failedB = false
): SpeedBadge {
  if (failedA && failedB) {
    return {
      text: "Both failed",
      classes: "border-rose-500/35 bg-rose-500/10 text-rose-300",
      fasterSide: null,
    };
  }
  if (failedA) {
    return {
      text: "A failed",
      classes: "border-rose-500/35 bg-rose-500/10 text-rose-300",
      fasterSide: "b",
    };
  }
  if (failedB) {
    return {
      text: "B failed",
      classes: "border-rose-500/35 bg-rose-500/10 text-rose-300",
      fasterSide: "a",
    };
  }
  if (valA === null || valB === null || valA <= 0 || valB <= 0) {
    return {
      text: "—",
      classes: "border-slate-700/80 bg-slate-800/60 text-slate-400",
      fasterSide: null,
    };
  }

  const diff = Math.abs(valA - valB);
  const slower = Math.max(valA, valB);
  const faster = Math.min(valA, valB);
  if (diff < 20 || diff / slower < 0.05) {
    return {
      text: "Tie",
      classes: "border-slate-700/80 bg-slate-800/60 text-slate-400",
      fasterSide: null,
    };
  }

  const fasterSide: "a" | "b" = valA < valB ? "a" : "b";
  const sideLabel = fasterSide === "a" ? "A" : "B";
  const ratio = slower / faster;
  const label =
    ratio >= 1.5
      ? `${sideLabel} ${ratio.toFixed(1)}× faster`
      : `${sideLabel} ${Math.round(((slower - faster) / slower) * 100)}% faster`;

  return {
    text: label,
    classes:
      fasterSide === "a"
        ? "border-cyan-500/30 bg-cyan-500/10 text-cyan-300"
        : "border-indigo-500/30 bg-indigo-500/10 text-indigo-300",
    fasterSide,
  };
}

function RetrievalWaterfallRow({
  heading,
  headingAccent = "text-slate-300",
  telemetry,
  maxTotalMs,
}: {
  heading: string;
  headingAccent?: string;
  telemetry: RetrievalTelemetry;
  maxTotalMs: number;
}) {
  const safeMax = Math.max(1, maxTotalMs);
  const barScalePct = Math.min(100, Math.max(8, (telemetry.total_ms / safeMax) * 100));
  const rerankFallbackError =
    !telemetry.reranker_enabled &&
    !telemetry.rerank_timed_out &&
    (telemetry.rerank_candidates ?? 0) > 0;
  const showRerankStage =
    telemetry.reranker_enabled || Boolean(telemetry.rerank_timed_out) || rerankFallbackError;
  const stageSum = Math.max(
    1,
    telemetry.embed_ms +
      telemetry.db_search_ms +
      (showRerankStage ? telemetry.rerank_ms : 0)
  );
  const embedPct = (telemetry.embed_ms / stageSum) * 100;
  const rrfPct = (telemetry.db_search_ms / stageSum) * 100;
  const rerankPct = showRerankStage ? (telemetry.rerank_ms / stageSum) * 100 : 0;

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className={`truncate font-medium ${headingAccent}`}>{heading}</span>
        <span className="shrink-0 font-mono tabular-nums text-cyan-300">
          {formatDurationMs(telemetry.total_ms)}
        </span>
      </div>

      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800/90">
        <div className="flex h-full overflow-hidden rounded-full" style={{ width: `${barScalePct}%` }}>
          {telemetry.embed_ms > 0 && (
            <div
              className="h-full bg-cyan-400"
              style={{ width: `${embedPct}%`, minWidth: "3px" }}
            />
          )}
          {telemetry.db_search_ms > 0 && (
            <div
              className="h-full border-l border-slate-950/60 bg-indigo-400"
              style={{ width: `${rrfPct}%`, minWidth: "3px" }}
            />
          )}
          {showRerankStage && telemetry.rerank_ms > 0 && (
            <div
              className={`h-full border-l border-slate-950/60 ${
                telemetry.rerank_timed_out || rerankFallbackError
                  ? "bg-rose-400/80"
                  : "bg-amber-400"
              }`}
              style={{ width: `${rerankPct}%`, minWidth: "3px" }}
            />
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 font-mono text-xs text-slate-400">
        <Tooltip
          align="left"
          position="top"
          content="Time spent turning your question into a searchable format (faster when cached)."
        >
          <span className="inline-flex cursor-help items-center gap-1 hover:text-slate-200">
            <span className="h-1.5 w-1.5 rounded-full bg-cyan-400" />
            Embed {formatDurationMs(telemetry.embed_ms)}
          </span>
        </Tooltip>
        <Tooltip
          align="center"
          position="top"
          content="Time spent searching your document by both meaning and exact keywords, then combining the results."
        >
          <span className="inline-flex cursor-help items-center gap-1 hover:text-slate-200">
            <span className="h-1.5 w-1.5 rounded-full bg-indigo-400" />
            RRF {formatDurationMs(telemetry.db_search_ms)}
          </span>
        </Tooltip>
        {telemetry.reranker_enabled && (
          <Tooltip
            align="right"
            position="top"
            content={[
              "Time spent double-checking the top search matches to put the best passages first.",
              telemetry.reranker_model
                ? `Model: ${telemetry.reranker_model}${
                    telemetry.llm_reranker_model ? ` (${telemetry.llm_reranker_model})` : ""
                  }${
                    telemetry.reranker_max_length ? ` (max ${telemetry.reranker_max_length} tok)` : ""
                  }.`
                : "",
              telemetry.rerank_cost_usd && telemetry.rerank_cost_usd > 0
                ? `Cost: $${telemetry.rerank_cost_usd.toFixed(telemetry.rerank_cost_usd < 0.0001 ? 6 : 4)} (${telemetry.rerank_input_tokens ?? 0}→${telemetry.rerank_output_tokens ?? 0} tok).`
                : "",
            ]
              .filter(Boolean)
              .join(" ")}
          >
            <span className="inline-flex cursor-help items-center gap-1 hover:text-slate-200">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
              Rerank {formatDurationMs(telemetry.rerank_ms)}
              {telemetry.reranker_model && (
                <span className="rounded border border-amber-500/30 bg-amber-500/10 px-1 py-0.5 text-[10px] font-medium text-amber-200">
                  {formatRerankerModelShort(telemetry.reranker_model, telemetry.llm_reranker_model)}
                </span>
              )}
            </span>
          </Tooltip>
        )}
        {telemetry.rerank_timed_out && (
          <span className="rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[11px] font-medium text-amber-200">
            Rerank timed out ({formatDurationMs(telemetry.rerank_ms)})
            {telemetry.reranker_model
              ? ` · ${formatRerankerModelShort(telemetry.reranker_model, telemetry.llm_reranker_model)}`
              : ""}{" "}
            · RRF fallback
          </span>
        )}
        {rerankFallbackError && (
          <span className="rounded border border-rose-500/40 bg-rose-500/15 px-1.5 py-0.5 text-[11px] font-medium text-rose-200">
            Rerank fallback ({formatRerankerModelShort(telemetry.reranker_model, telemetry.llm_reranker_model)}) · RRF
          </span>
        )}
      </div>

      <Tooltip
        align="left"
        position="top"
        content="How matches were narrowed down: meaning matches + keyword matches → unique combined results → final passages sent to the AI."
      >
        <div className="cursor-help font-mono text-xs text-slate-400">
          {formatRetrievalModeShort(telemetry.retrieval_mode ?? "hybrid_rrf")} · Dense{" "}
          {telemetry.dense_candidates} · Sparse {telemetry.sparse_candidates} → Fused{" "}
          {telemetry.fused_candidates} → Hydrated {telemetry.hydrated_candidates}
          {telemetry.reranker_enabled && (telemetry.rerank_candidates ?? 0) > 0
            ? ` → Reranked ${telemetry.rerank_candidates}`
            : telemetry.rerank_timed_out && (telemetry.rerank_candidates ?? 0) > 0
              ? ` → Rerank timeout (${telemetry.rerank_candidates} pool)`
              : rerankFallbackError
                ? ` → Rerank fallback (${telemetry.rerank_candidates} pool)`
                : ""}
          {telemetry.context_tokens && telemetry.context_tokens > 0
            ? ` · ${telemetry.context_tokens} tok`
            : ""}
        </div>
      </Tooltip>
    </div>
  );
}

function HeadToHeadLatencyRow({
  label,
  tooltip,
  valA,
  valB,
  failedA = false,
  failedB = false,
}: {
  label: string;
  tooltip: string;
  valA: number | null;
  valB: number | null;
  failedA?: boolean;
  failedB?: boolean;
}) {
  const badge = formatSpeedBadge(valA, valB, failedA, failedB);
  const safeA = valA !== null && valA > 0 ? valA : 0;
  const safeB = valB !== null && valB > 0 ? valB : 0;
  const total = safeA + safeB;
  const shareA = total > 0 ? (safeA / total) * 100 : 0;
  const shareB = total > 0 ? (safeB / total) * 100 : 0;

  const displayA = failedA && safeA === 0 ? "Failed" : valA !== null && valA > 0 ? formatDurationMs(valA) : "—";
  const displayB = failedB && safeB === 0 ? "Failed" : valB !== null && valB > 0 ? formatDurationMs(valB) : "—";

  return (
    <div className="space-y-1.5 rounded-lg border border-slate-800/70 bg-slate-950/40 px-2.5 py-2">
      <div className="flex items-center justify-between gap-2 text-xs">
        <Tooltip align="left" position="top" content={tooltip}>
          <span className="cursor-help font-medium text-slate-200 transition-colors hover:text-white">
            {label}
          </span>
        </Tooltip>
        <span className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-semibold ${badge.classes}`}>
          {badge.text}
        </span>
      </div>

      <div className="flex items-center justify-between font-mono text-xs tabular-nums">
        <span
          className={
            failedA && safeA === 0
              ? "text-rose-300"
              : badge.fasterSide === "a"
                ? "font-semibold text-cyan-200"
                : "text-cyan-300/75"
          }
        >
          A {displayA}
        </span>
        <span
          className={
            failedB && safeB === 0
              ? "text-rose-300"
              : badge.fasterSide === "b"
                ? "font-semibold text-indigo-200"
                : "text-indigo-300/75"
          }
        >
          B {displayB}
        </span>
      </div>

      <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-800/90">
        {total > 0 && (
          <>
            <div
              className={`h-full transition-all duration-300 ${
                badge.fasterSide === "a" || badge.fasterSide === null
                  ? "bg-cyan-400"
                  : "bg-cyan-400/35"
              }`}
              style={{ width: `${shareA}%` }}
            />
            {safeA > 0 && safeB > 0 && <div className="h-full w-px shrink-0 bg-slate-950" />}
            <div
              className={`h-full transition-all duration-300 ${
                badge.fasterSide === "b" || badge.fasterSide === null
                  ? "bg-indigo-400"
                  : "bg-indigo-400/35"
              }`}
              style={{ width: `${shareB}%` }}
            />
          </>
        )}
      </div>
    </div>
  );
}

export function LatencyBreakdown({
  run,
  strategyNameA,
  strategyNameB,
}: LatencyBreakdownProps) {
  const [expanded, setExpanded] = useState(true);
  const hasDualRetrieval = run.retrieval_b !== null;
  const retA = run.retrieval_a.telemetry;
  const retB = run.retrieval_b?.telemetry ?? null;
  const maxRetrievalMs = retB ? Math.max(1, retA.total_ms, retB.total_ms) : Math.max(1, retA.total_ms);
  const retrievalSpeedBadge = retB ? formatSpeedBadge(retA.total_ms, retB.total_ms) : null;

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center gap-1.5 text-left text-xs font-semibold uppercase tracking-wider text-slate-300 transition hover:text-white"
      >
        <Gauge className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
        <span>Latency Waterfall</span>
        <ChevronDown
          className={`ml-auto h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform duration-200 ${
            expanded ? "rotate-180" : ""
          }`}
        />
      </button>

      {expanded && (
        <div className="mt-3 space-y-3">

      {hasDualRetrieval && retB ? (
        <div className="space-y-3 rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="font-medium text-slate-300">Retrieval Waterfall (A vs B)</span>
            {retrievalSpeedBadge && (
              <span
                className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-semibold ${retrievalSpeedBadge.classes}`}
              >
                {retrievalSpeedBadge.text}
              </span>
            )}
          </div>
          <RetrievalWaterfallRow
            heading={`A · ${strategyNameA ?? retA.strategy}`}
            headingAccent="text-cyan-200"
            telemetry={retA}
            maxTotalMs={maxRetrievalMs}
          />
          <div className="border-t border-slate-800/70 pt-2.5">
            <RetrievalWaterfallRow
              heading={`B · ${strategyNameB ?? retB.strategy}`}
              headingAccent="text-indigo-200"
              telemetry={retB}
              maxTotalMs={maxRetrievalMs}
            />
          </div>
        </div>
      ) : (
        <div className="rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5">
          <RetrievalWaterfallRow
            heading={`Shared Retrieval · ${strategyNameA ?? (retA.strategy || "index")}`}
            telemetry={retA}
            maxTotalMs={maxRetrievalMs}
          />
        </div>
      )}

      <div className="space-y-2.5 rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5">
        <div className="text-xs font-medium text-slate-300">
          Generation Timing
        </div>

        <HeadToHeadLatencyRow
          label="TTFT"
          tooltip="Time to first word — how long until the answer starts appearing on screen."
          valA={run.metrics_a.ttft_ms}
          valB={run.metrics_b.ttft_ms}
          failedA={Boolean(run.metrics_a.error)}
          failedB={Boolean(run.metrics_b.error)}
        />

        <HeadToHeadLatencyRow
          label="Total Generation"
          tooltip="Total time from starting the answer until the last word finishes (or it fails)."
          valA={run.metrics_a.total_ms}
          valB={run.metrics_b.total_ms}
          failedA={Boolean(run.metrics_a.error) && !run.response_a.trim()}
          failedB={Boolean(run.metrics_b.error) && !run.response_b.trim()}
        />
      </div>
        </div>
      )}
    </div>
  );
}
