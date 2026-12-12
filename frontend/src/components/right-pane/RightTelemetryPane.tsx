import { Activity, BarChart3, Check, Copy, ExternalLink, Layers, PanelRightClose } from "lucide-react";
import { useEffect, useState } from "react";
import type { ActiveCitationPreview, ArenaRunRead } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";
import { ChunksInspector } from "./ChunksInspector";
import { EvalVerdictCard } from "./EvalVerdictCard";
import { LatencyBreakdown } from "./LatencyBreakdown";
import { SessionBenchmarks } from "./SessionBenchmarks";

interface RightTelemetryPaneProps {
  documentId: string | null;
  selectedRun: ArenaRunRead | null;
  runs: ArenaRunRead[];
  evaluating: boolean;
  highlightedCitation: ActiveCitationPreview | null;
  onCollapse?: () => void;
}

type TelemetryTab = "inspector" | "benchmarks";

export function RightTelemetryPane({
  documentId,
  selectedRun,
  runs,
  evaluating,
  highlightedCitation,
  onCollapse,
}: RightTelemetryPaneProps) {
  const [tab, setTab] = useState<TelemetryTab>("inspector");
  const [copiedTraceId, setCopiedTraceId] = useState<string | null>(null);

  useEffect(() => {
    if (highlightedCitation) {
      setTab("inspector");
    }
  }, [highlightedCitation]);

  useEffect(() => {
    setCopiedTraceId(null);
  }, [selectedRun?.id]);

  const latestRun = runs[runs.length - 1];
  const benchmarksRefreshKey = `${runs.length}:${latestRun?.id ?? ""}:${latestRun?.eval_result?.eval_ms ?? ""}:${evaluating ? "1" : "0"}`;

  const labelA =
    selectedRun?.mode === "strategy_comparison"
      ? selectedRun.retrieval_a.telemetry.strategy || "Strategy A"
      : selectedRun?.mode === "ablation"
        ? `${selectedRun.model_a} (${selectedRun.retrieval_a.telemetry.strategy || "A"})`
        : selectedRun?.model_a || "Side A";
  const labelB =
    selectedRun?.mode === "strategy_comparison"
      ? selectedRun.retrieval_b?.telemetry.strategy || "Strategy B"
      : selectedRun?.mode === "ablation"
        ? `${selectedRun.model_b} (${(selectedRun.retrieval_b ?? selectedRun.retrieval_a).telemetry.strategy || "B"})`
        : selectedRun?.model_b || "Side B";

  return (
    <aside className="flex h-full min-h-0 flex-col border-l border-slate-800/90 bg-slate-950">
      <div className="flex items-center justify-between gap-2 border-b border-slate-800/80 px-4 py-3">
        {onCollapse && (
          <div className="lg:hidden">
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="Hide Telemetry & Evals panel"
            >
              <button
                type="button"
                onClick={onCollapse}
                aria-label="Hide Telemetry & Evals panel"
                className="rounded-lg border border-slate-800 p-1.5 text-slate-400 transition hover:bg-slate-900 hover:text-slate-200"
              >
                <PanelRightClose className="h-3.5 w-3.5" />
              </button>
            </Tooltip>
          </div>
        )}
        <div className="flex items-center gap-2">
          <Activity className="h-4 w-4 text-indigo-400" />
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Telemetry &amp; Evals
            </h2>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-1 border-b border-slate-800/80 bg-slate-950/80 px-4 py-2 text-xs">
        <button
          type="button"
          onClick={() => setTab("inspector")}
          className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 font-medium transition ${
            tab === "inspector"
              ? "bg-indigo-500/20 text-indigo-200"
              : "text-slate-400 hover:text-slate-200"
          }`}
        >
          <Layers className="h-3.5 w-3.5" />
          <span>Run Inspector</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("benchmarks")}
          className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 font-medium transition ${
            tab === "benchmarks"
              ? "bg-cyan-500/20 text-cyan-200"
              : "text-slate-400 hover:text-slate-200"
          }`}
        >
          <BarChart3 className="h-3.5 w-3.5" />
          <span>Benchmarks</span>
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        {tab === "benchmarks" ? (
          <>
            {selectedRun?.langfuse_trace_id && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800/90 bg-slate-900/50 px-3 py-2 text-xs">
                <div className="flex min-w-0 items-center gap-2">
                  <span className="shrink-0 font-semibold uppercase tracking-wider text-slate-400">
                    Langfuse Trace
                  </span>
                  <code className="truncate font-mono text-[11px] text-cyan-200">
                    {selectedRun.langfuse_trace_id.slice(0, 12)}…
                  </code>
                  <button
                    type="button"
                    aria-label="Copy Langfuse trace ID"
                    onClick={() => {
                      const traceId = selectedRun.langfuse_trace_id;
                      if (!traceId) return;
                      void navigator.clipboard?.writeText(traceId).then(() => {
                        setCopiedTraceId(traceId);
                      });
                    }}
                    className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 text-[11px] text-slate-300 transition hover:border-slate-600 hover:text-white"
                  >
                    {copiedTraceId === selectedRun.langfuse_trace_id ? (
                      <>
                        <Check className="h-3 w-3 text-emerald-400" />
                        <span className="text-emerald-300">Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        <span>Copy</span>
                      </>
                    )}
                  </button>
                </div>

                {selectedRun.langfuse_trace_url && (
                  <a
                    href={selectedRun.langfuse_trace_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex shrink-0 items-center gap-1 rounded-md border border-indigo-500/35 bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-200 transition hover:border-indigo-400/60 hover:bg-indigo-500/25"
                  >
                    <span>Open in Langfuse</span>
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
            )}
            <SessionBenchmarks documentId={documentId} refreshKey={benchmarksRefreshKey} />
          </>
        ) : !selectedRun ? (
          <div className="flex h-full items-center justify-center p-2 text-center">
            <div className="space-y-2 rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-5">
              <Activity className="mx-auto h-6 w-6 text-indigo-400/80" />
              <p className="text-sm leading-relaxed text-slate-400">
                Submit a query or click any Arena trial card to inspect retrieval latency
                waterfalls, retrieved chunk scores, and LLM-as-a-Judge verdicts.
              </p>
            </div>
          </div>
        ) : (
          <>
            <EvalVerdictCard
              evalResult={selectedRun.eval_result}
              evaluating={evaluating}
              labelA={labelA}
              labelB={labelB}
              sideAFailed={Boolean(selectedRun.metrics_a.error)}
              sideBFailed={Boolean(selectedRun.metrics_b.error)}
              strictCitationsA={selectedRun.config_a?.strict_citations ?? true}
              strictCitationsB={selectedRun.config_b?.strict_citations ?? true}
            />
            <LatencyBreakdown run={selectedRun} />
            <ChunksInspector run={selectedRun} highlightedCitation={highlightedCitation} />
          </>
        )}
      </div>
    </aside>
  );
}
