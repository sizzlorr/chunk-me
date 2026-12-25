import { Activity, BarChart3, Compass, Layers, PanelRightClose } from "lucide-react";
import { useEffect, useState } from "react";
import type { ActiveCitationPreview, ArenaRunRead, IndexJobStatus } from "../../api/types";
import { formatStrategyType } from "../../utils/format";
import { Tooltip } from "../ui/Tooltip";
import { ChunksInspector } from "./ChunksInspector";
import { EvalVerdictCard } from "./EvalVerdictCard";
import { LatencyBreakdown } from "./LatencyBreakdown";
import { SessionBenchmarks } from "./SessionBenchmarks";
import { VectorMap } from "./VectorMap";

interface RightTelemetryPaneProps {
  documentId: string | null;
  selectedRun: ArenaRunRead | null;
  runs: ArenaRunRead[];
  indexes?: IndexJobStatus[];
  evaluating: boolean;
  highlightedCitation: ActiveCitationPreview | null;
  indexNameById?: ReadonlyMap<string, string>;
  onCollapse?: () => void;
}

type TelemetryTab = "inspector" | "vector_map" | "benchmarks";

export function RightTelemetryPane({
  documentId,
  selectedRun,
  runs,
  indexes = [],
  evaluating,
  highlightedCitation,
  indexNameById,
  onCollapse,
}: RightTelemetryPaneProps) {
  const [tab, setTab] = useState<TelemetryTab>("inspector");

  useEffect(() => {
    if (highlightedCitation) {
      setTab("inspector");
    }
  }, [highlightedCitation]);

  const latestRun = runs[runs.length - 1];
  const benchmarksRefreshKey = `${runs.length}:${latestRun?.id ?? ""}:${latestRun?.eval_result?.eval_ms ?? ""}:${evaluating ? "1" : "0"}`;

  const strategyNameA = selectedRun
    ? (indexNameById?.get(selectedRun.index_a_id) ??
      formatStrategyType(selectedRun.retrieval_a.telemetry.strategy || "Strategy A"))
    : "Strategy A";
  const strategyNameB = selectedRun
    ? ((selectedRun.index_b_id ? indexNameById?.get(selectedRun.index_b_id) : undefined) ??
      formatStrategyType(
        (selectedRun.retrieval_b ?? selectedRun.retrieval_a).telemetry.strategy || "Strategy B"
      ))
    : "Strategy B";

  const labelA =
    selectedRun?.mode === "strategy_comparison"
      ? strategyNameA
      : selectedRun?.mode === "ablation"
        ? `${selectedRun.model_a} (${strategyNameA})`
        : selectedRun?.model_a || "Side A";
  const labelB =
    selectedRun?.mode === "strategy_comparison"
      ? strategyNameB
      : selectedRun?.mode === "ablation"
        ? `${selectedRun.model_b} (${strategyNameB})`
        : selectedRun?.model_b || "Side B";

  return (
    <aside className="flex h-full min-h-0 flex-col bg-[var(--bg-pane)]">
      <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <Activity className="h-4 w-4 text-[var(--accent-primary)]" />
          <h2 className="text-[13px] font-medium text-[var(--text-secondary)]">
            Telemetry &amp; Evals
          </h2>
        </div>
        {onCollapse && (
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
              className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              <PanelRightClose className="h-3.5 w-3.5" />
            </button>
          </Tooltip>
        )}
      </div>

      <div className="grid grid-cols-3 gap-1 border-b border-[var(--border-subtle)] px-2 py-2 text-[11px]">
        <button
          type="button"
          aria-label="Run Inspector"
          onClick={() => setTab("inspector")}
          className={`inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-lg px-1.5 py-1.5 font-medium transition ${
            tab === "inspector"
              ? "bg-[var(--accent-soft)] text-[var(--accent-primary)]"
              : "text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]"
          }`}
        >
          <Layers className="h-3 w-3 shrink-0" />
          <span>Inspector</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("vector_map")}
          className={`inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-lg px-1.5 py-1.5 font-medium transition ${
            tab === "vector_map"
              ? "bg-[var(--accent-soft)] text-[var(--accent-primary)]"
              : "text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]"
          }`}
        >
          <Compass className="h-3 w-3 shrink-0" />
          <span>Vector Map</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("benchmarks")}
          className={`inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-lg px-1.5 py-1.5 font-medium transition ${
            tab === "benchmarks"
              ? "bg-[var(--accent-soft)] text-[var(--accent-primary)]"
              : "text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]"
          }`}
        >
          <BarChart3 className="h-3 w-3 shrink-0" />
          <span>Benchmarks</span>
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3.5">
        {tab === "benchmarks" ? (
          <SessionBenchmarks documentId={documentId} refreshKey={benchmarksRefreshKey} />
        ) : tab === "vector_map" ? (
          <VectorMap
            documentId={documentId}
            selectedRun={selectedRun}
            indexes={indexes}
            indexNameById={indexNameById}
            strategyNameA={strategyNameA}
            strategyNameB={strategyNameB}
          />
        ) : !selectedRun ? (
          <div className="flex h-full items-center justify-center p-2 text-center">
            <div className="space-y-2 rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-5">
              <Activity className="mx-auto h-6 w-6 text-[var(--accent-primary)] opacity-80" />
              <p className="text-sm leading-relaxed text-[var(--text-muted)]">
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
            <LatencyBreakdown
              run={selectedRun}
              strategyNameA={strategyNameA}
              strategyNameB={strategyNameB}
            />
            <ChunksInspector run={selectedRun} highlightedCitation={highlightedCitation} />
          </>
        )}
      </div>
    </aside>
  );
}
