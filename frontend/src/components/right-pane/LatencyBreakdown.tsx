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
      classes: "bg-[var(--status-danger-soft)] text-[var(--status-danger)]",
      fasterSide: null,
    };
  }
  if (failedA) {
    return {
      text: "A failed",
      classes: "bg-[var(--status-danger-soft)] text-[var(--status-danger)]",
      fasterSide: "b",
    };
  }
  if (failedB) {
    return {
      text: "B failed",
      classes: "bg-[var(--status-danger-soft)] text-[var(--status-danger)]",
      fasterSide: "a",
    };
  }
  if (valA === null || valB === null || valA <= 0 || valB <= 0) {
    return {
      text: "—",
      classes: "bg-[var(--bg-surface-elevated)] text-[var(--text-muted)]",
      fasterSide: null,
    };
  }

  const diff = Math.abs(valA - valB);
  const slower = Math.max(valA, valB);
  const faster = Math.min(valA, valB);
  if (diff < 20 || diff / slower < 0.05) {
    return {
      text: "Tie",
      classes: "bg-[var(--bg-surface-elevated)] text-[var(--text-muted)]",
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
        ? "bg-[var(--side-a-soft)] text-[var(--side-a)]"
        : "bg-[var(--side-b-soft)] text-[var(--side-b)]",
    fasterSide,
  };
}

export function getLatencySummaryMeta(run: ArenaRunRead): {
  summaryText: string;
  badgeText: string;
  badgeClasses: string;
} {
  const retA = run.retrieval_a.telemetry;
  const retB = run.retrieval_b?.telemetry ?? null;
  const failedA = Boolean(run.metrics_a.error) && !run.response_a.trim();
  const failedB = Boolean(run.metrics_b.error) && !run.response_b.trim();
  const genSummaryA = failedA
    ? "fail"
    : run.metrics_a.total_ms !== null && run.metrics_a.total_ms > 0
      ? formatDurationMs(run.metrics_a.total_ms)
      : "—";
  const genSummaryB = failedB
    ? "fail"
    : run.metrics_b.total_ms !== null && run.metrics_b.total_ms > 0
      ? formatDurationMs(run.metrics_b.total_ms)
      : "—";
  const retrievalSummary = retB
    ? `Ret ${formatDurationMs(retA.total_ms)}/${formatDurationMs(retB.total_ms)}`
    : `Retrieval ${formatDurationMs(retA.total_ms)}`;
  const badge = formatSpeedBadge(run.metrics_a.total_ms, run.metrics_b.total_ms, failedA, failedB);
  return {
    summaryText: `${retrievalSummary} · A ${genSummaryA} vs B ${genSummaryB}`,
    badgeText: badge.text,
    badgeClasses: badge.classes,
  };
}

function RetrievalWaterfallRow({
  heading,
  headingAccent = "text-[var(--text-secondary)]",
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
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className={`truncate font-medium ${headingAccent}`}>{heading}</span>
        <span className="shrink-0 font-mono tabular-nums text-[var(--side-a)]">
          {formatDurationMs(telemetry.total_ms)}
        </span>
      </div>

      <div className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--bg-surface-elevated)]">
        <div className="flex h-full overflow-hidden rounded-full" style={{ width: `${barScalePct}%` }}>
          {telemetry.embed_ms > 0 && (
            <div
              className="h-full bg-[var(--side-a)]"
              style={{ width: `${embedPct}%`, minWidth: "3px" }}
            />
          )}
          {telemetry.db_search_ms > 0 && (
            <div
              className="h-full border-l border-[var(--bg-surface)] bg-[var(--side-b)]"
              style={{ width: `${rrfPct}%`, minWidth: "3px" }}
            />
          )}
          {showRerankStage && telemetry.rerank_ms > 0 && (
            <div
              className={`h-full border-l border-[var(--bg-surface)] ${
                telemetry.rerank_timed_out || rerankFallbackError
                  ? "bg-[var(--status-danger)]"
                  : "bg-[var(--status-warning)]"
              }`}
              style={{ width: `${rerankPct}%`, minWidth: "3px" }}
            />
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--text-muted)]">
        <Tooltip
          align="left"
          position="top"
          content="Time spent turning your question into a searchable format (faster when cached)."
        >
          <span className="inline-flex cursor-help items-center gap-1 hover:text-[var(--text-primary)]">
            <span className="h-2 w-2 rounded-full bg-[var(--side-a)]" />
            Embed{" "}
            <span className="font-mono tabular-nums">{formatDurationMs(telemetry.embed_ms)}</span>
          </span>
        </Tooltip>
        <Tooltip
          align="center"
          position="top"
          content="Time spent searching your document by both meaning and exact keywords, then combining the results."
        >
          <span className="inline-flex cursor-help items-center gap-1 hover:text-[var(--text-primary)]">
            <span className="h-2 w-2 rounded-full bg-[var(--side-b)]" />
            RRF{" "}
            <span className="font-mono tabular-nums">
              {formatDurationMs(telemetry.db_search_ms)}
            </span>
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
            <span className="inline-flex cursor-help items-center gap-1 hover:text-[var(--text-primary)]">
              <span className="h-2 w-2 rounded-full bg-[var(--status-warning)]" />
              Rerank{" "}
              <span className="font-mono tabular-nums">
                {formatDurationMs(telemetry.rerank_ms)}
              </span>
              {telemetry.reranker_model && (
                <span className="rounded bg-[var(--status-warning-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--status-warning)]">
                  {formatRerankerModelShort(telemetry.reranker_model, telemetry.llm_reranker_model)}
                </span>
              )}
            </span>
          </Tooltip>
        )}
        {telemetry.rerank_timed_out && (
          <span className="rounded bg-[var(--status-warning-soft)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--status-warning)]">
            Rerank timed out (
            <span className="font-mono tabular-nums">
              {formatDurationMs(telemetry.rerank_ms)}
            </span>
            )
            {telemetry.reranker_model
              ? ` · ${formatRerankerModelShort(telemetry.reranker_model, telemetry.llm_reranker_model)}`
              : ""}{" "}
            · RRF fallback
          </span>
        )}
        {rerankFallbackError && (
          <span className="rounded bg-[var(--status-danger-soft)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--status-danger)]">
            Rerank fallback ({formatRerankerModelShort(telemetry.reranker_model, telemetry.llm_reranker_model)}) · RRF
          </span>
        )}
      </div>

      <Tooltip
        align="left"
        position="top"
        content="How matches were narrowed down: meaning matches + keyword matches → unique combined results → final passages sent to the AI."
      >
        <div className="cursor-help text-xs text-[var(--text-muted)]">
          {formatRetrievalModeShort(telemetry.retrieval_mode ?? "hybrid_rrf")} · Dense{" "}
          <span className="font-mono tabular-nums">{telemetry.dense_candidates}</span> · Sparse{" "}
          <span className="font-mono tabular-nums">{telemetry.sparse_candidates}</span> → Fused{" "}
          <span className="font-mono tabular-nums">{telemetry.fused_candidates}</span> → Hydrated{" "}
          <span className="font-mono tabular-nums">{telemetry.hydrated_candidates}</span>
          {telemetry.reranker_enabled && (telemetry.rerank_candidates ?? 0) > 0 ? (
            <>
              {" "}
              → Reranked{" "}
              <span className="font-mono tabular-nums">{telemetry.rerank_candidates}</span>
            </>
          ) : telemetry.rerank_timed_out && (telemetry.rerank_candidates ?? 0) > 0 ? (
            <>
              {" "}
              → Rerank timeout (
              <span className="font-mono tabular-nums">{telemetry.rerank_candidates}</span> pool)
            </>
          ) : rerankFallbackError ? (
            <>
              {" "}
              → Rerank fallback (
              <span className="font-mono tabular-nums">{telemetry.rerank_candidates}</span> pool)
            </>
          ) : null}
          {telemetry.context_tokens && telemetry.context_tokens > 0 ? (
            <>
              {" "}
              · <span className="font-mono tabular-nums">{telemetry.context_tokens}</span> tok
            </>
          ) : null}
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

  const displayA =
    failedA && safeA === 0
      ? "Failed"
      : valA !== null && valA > 0
        ? formatDurationMs(valA)
        : "—";
  const displayB =
    failedB && safeB === 0
      ? "Failed"
      : valB !== null && valB > 0
        ? formatDurationMs(valB)
        : "—";

  return (
    <div className="space-y-1.5 py-2.5 first:pt-0 last:pb-0">
      <div className="flex items-center justify-between gap-2 text-xs">
        <Tooltip align="left" position="top" content={tooltip}>
          <span className="cursor-help font-medium text-[var(--text-primary)] transition-colors hover:text-[var(--accent-primary)]">
            {label}
          </span>
        </Tooltip>
        <span
          className={`rounded-md px-1.5 py-0.5 font-mono text-[11px] font-medium tabular-nums ${badge.classes}`}
        >
          {badge.text}
        </span>
      </div>

      <div className="flex items-center justify-between font-mono text-xs tabular-nums">
        <span
          className={
            failedA && safeA === 0
              ? "text-[var(--status-danger)]"
              : badge.fasterSide === "a"
                ? "font-semibold text-[var(--side-a)]"
                : "text-[var(--side-a)] opacity-75"
          }
        >
          A {displayA}
        </span>
        <span
          className={
            failedB && safeB === 0
              ? "text-[var(--status-danger)]"
              : badge.fasterSide === "b"
                ? "font-semibold text-[var(--side-b)]"
                : "text-[var(--side-b)] opacity-75"
          }
        >
          B {displayB}
        </span>
      </div>

      <div className="flex h-2 w-full overflow-hidden rounded-full bg-[var(--bg-surface-elevated)]">
        {total > 0 && (
          <>
            <div
              className={`h-full bg-[var(--side-a)] transition-all duration-300 ${
                badge.fasterSide === "a" || badge.fasterSide === null ? "opacity-100" : "opacity-35"
              }`}
              style={{ width: `${shareA}%` }}
            />
            {safeA > 0 && safeB > 0 && (
              <div className="h-full w-px shrink-0 bg-[var(--bg-pane)]" />
            )}
            <div
              className={`h-full bg-[var(--side-b)] transition-all duration-300 ${
                badge.fasterSide === "b" || badge.fasterSide === null ? "opacity-100" : "opacity-35"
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
  const [expanded, setExpanded] = useState(false);
  const hasDualRetrieval = run.retrieval_b !== null;
  const retA = run.retrieval_a.telemetry;
  const retB = run.retrieval_b?.telemetry ?? null;
  const maxRetrievalMs = retB
    ? Math.max(1, retA.total_ms, retB.total_ms)
    : Math.max(1, retA.total_ms);
  const retrievalSpeedBadge = retB ? formatSpeedBadge(retA.total_ms, retB.total_ms) : null;
  const { summaryText } = getLatencySummaryMeta(run);

  return (
    <div className="rounded-2xl bg-[var(--bg-surface)] p-3">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full cursor-pointer items-center gap-2 text-left transition hover:text-[var(--text-primary)]"
      >
        <div className="flex shrink-0 items-center gap-1.5 text-[13px] font-medium text-[var(--text-secondary)]">
          <Gauge className="h-3.5 w-3.5 shrink-0 text-[var(--side-a)]" />
          <span>Latency Waterfall</span>
        </div>
        <span
          title={summaryText}
          className="ml-auto min-w-0 truncate font-mono text-[11px] tabular-nums text-[var(--text-muted)]"
        >
          {summaryText}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-200 ${
            expanded ? "rotate-180" : ""
          }`}
        />
      </button>

      {expanded && (
        <div className="mt-3 space-y-3 border-t border-[var(--border-subtle)] pt-3">
          {hasDualRetrieval && retB ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2 text-xs">
                <span className="font-medium text-[var(--text-secondary)]">
                  Retrieval Waterfall (A vs B)
                </span>
                {retrievalSpeedBadge && (
                  <span
                    className={`rounded-md px-1.5 py-0.5 font-mono text-[11px] font-medium tabular-nums ${retrievalSpeedBadge.classes}`}
                  >
                    {retrievalSpeedBadge.text}
                  </span>
                )}
              </div>
              <RetrievalWaterfallRow
                heading={`A · ${strategyNameA ?? retA.strategy}`}
                headingAccent="text-[var(--side-a)]"
                telemetry={retA}
                maxTotalMs={maxRetrievalMs}
              />
              <div className="border-t border-[var(--border-subtle)] pt-2.5">
                <RetrievalWaterfallRow
                  heading={`B · ${strategyNameB ?? retB.strategy}`}
                  headingAccent="text-[var(--side-b)]"
                  telemetry={retB}
                  maxTotalMs={maxRetrievalMs}
                />
              </div>
            </div>
          ) : (
            <RetrievalWaterfallRow
              heading={`Shared Retrieval · ${strategyNameA ?? (retA.strategy || "index")}`}
              telemetry={retA}
              maxTotalMs={maxRetrievalMs}
            />
          )}

          <div className="space-y-2 border-t border-[var(--border-subtle)] pt-3">
            <div className="text-xs font-medium text-[var(--text-secondary)]">
              Generation Timing
            </div>

            <div className="divide-y divide-[var(--border-subtle)]">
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
        </div>
      )}
    </div>
  );
}
