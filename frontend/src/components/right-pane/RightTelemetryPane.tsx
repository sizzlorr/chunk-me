import { Activity, BarChart3, Compass, Gauge, Layers, Loader2, PanelRightClose, Scale } from "lucide-react";
import { useEffect, useState } from "react";
import type { ActiveCitationPreview, ArenaRunRead, IndexJobStatus } from "../../api/types";
import { formatStrategyType } from "../../utils/format";
import { SectionModal, SidepanelSectionButton } from "../ui/SectionModal";
import { Tooltip } from "../ui/Tooltip";
import { ChunksInspector } from "./ChunksInspector";
import { EvalVerdictCard, getVerdictSummaryMeta } from "./EvalVerdictCard";
import { LatencyBreakdown, getLatencySummaryMeta } from "./LatencyBreakdown";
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
type RightSectionKey = "verdict" | "latency" | "chunks" | null;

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
  const [openSection, setOpenSection] = useState<RightSectionKey>(null);

  useEffect(() => {
    setOpenSection(null);
  }, [documentId]);

  useEffect(() => {
    if (highlightedCitation) {
      setTab("inspector");
      setOpenSection("chunks");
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

  const verdictMeta = selectedRun
    ? getVerdictSummaryMeta(selectedRun.eval_result, evaluating)
    : null;
  const latencyMeta = selectedRun ? getLatencySummaryMeta(selectedRun) : null;
  const chunksCountA = selectedRun?.retrieval_a.chunks.length ?? 0;
  const chunksCountB = selectedRun?.retrieval_b?.chunks.length ?? null;
  const nearMissCount = selectedRun
    ? (selectedRun.retrieval_a.near_miss_chunks?.length ?? 0) +
      (selectedRun.retrieval_b?.near_miss_chunks?.length ?? 0)
    : 0;
  const chunksSummary =
    chunksCountB !== null
      ? `Side A: ${chunksCountA} · Side B: ${chunksCountB}`
      : `${chunksCountA} passage${chunksCountA === 1 ? "" : "s"} retrieved${
          nearMissCount > 0 ? ` · ${nearMissCount} near-miss` : ""
        }`;

  return (
    <aside className="flex h-full min-h-0 flex-col bg-[var(--bg-pane)]">
      <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-3.5">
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

      <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-3">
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
            <div className="px-1 pb-0.5">
              <div className="text-[11px] font-medium text-[var(--text-muted)]">Selected trial</div>
              <div
                className="truncate text-xs font-medium text-[var(--text-primary)]"
                title={selectedRun.query}
              >
                {selectedRun.query}
              </div>
            </div>

            <SidepanelSectionButton
              tone={verdictMeta?.tone ?? "default"}
              icon={<Scale className="h-4 w-4 text-[var(--accent-primary)]" />}
              title="Judge Verdict"
              active={openSection === "verdict"}
              onClick={() => setOpenSection("verdict")}
              badge={
                verdictMeta && (
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${verdictMeta.badgeClasses}`}
                  >
                    {verdictMeta.isJudging && <Loader2 className="h-3 w-3 animate-spin" />}
                    <span>{verdictMeta.badgeText}</span>
                  </span>
                )
              }
              summary={verdictMeta?.summary}
            />

            <SidepanelSectionButton
              icon={<Gauge className="h-4 w-4 text-[var(--side-a)]" />}
              title="Latency"
              active={openSection === "latency"}
              onClick={() => setOpenSection("latency")}
              badge={
                latencyMeta && (
                  <span
                    className={`rounded-full px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums ${latencyMeta.badgeClasses}`}
                  >
                    {latencyMeta.badgeText}
                  </span>
                )
              }
              summary={
                latencyMeta && (
                  <span className="font-mono tabular-nums">{latencyMeta.summaryText}</span>
                )
              }
            />

            <SidepanelSectionButton
              icon={<Layers className="h-4 w-4 text-[var(--side-b)]" />}
              title="Retrieved Chunks"
              active={openSection === "chunks"}
              onClick={() => setOpenSection("chunks")}
              badge={
                <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-secondary)]">
                  {chunksCountB !== null ? `${chunksCountA}/${chunksCountB}` : chunksCountA}
                </span>
              }
              summary={chunksSummary}
            />
          </>
        )}
      </div>

      {/* Judge Verdict popup */}
      <SectionModal
        open={openSection === "verdict" && Boolean(selectedRun)}
        title="Judge Verdict"
        subtitle={selectedRun?.query}
        icon={<Scale className="h-4 w-4 text-[var(--accent-primary)]" />}
        maxWidth="max-w-xl"
        onClose={() => setOpenSection(null)}
      >
        {selectedRun && (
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
        )}
      </SectionModal>

      {/* Latency popup */}
      <SectionModal
        open={openSection === "latency" && Boolean(selectedRun)}
        title="Latency Waterfall"
        subtitle={selectedRun?.query}
        icon={<Gauge className="h-4 w-4 text-[var(--side-a)]" />}
        maxWidth="max-w-xl"
        onClose={() => setOpenSection(null)}
      >
        {selectedRun && (
          <LatencyBreakdown
            run={selectedRun}
            strategyNameA={strategyNameA}
            strategyNameB={strategyNameB}
          />
        )}
      </SectionModal>

      {/* Retrieved Chunks popup */}
      <SectionModal
        open={openSection === "chunks" && Boolean(selectedRun)}
        title="Retrieved Chunks"
        subtitle={selectedRun?.query}
        icon={<Layers className="h-4 w-4 text-[var(--side-b)]" />}
        badge={
          <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-secondary)]">
            {chunksCountB !== null ? `${chunksCountA} / ${chunksCountB}` : chunksCountA}
          </span>
        }
        maxWidth="max-w-3xl"
        onClose={() => setOpenSection(null)}
      >
        {selectedRun && (
          <ChunksInspector run={selectedRun} highlightedCitation={highlightedCitation} />
        )}
      </SectionModal>
    </aside>
  );
}
