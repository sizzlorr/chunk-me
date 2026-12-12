import { Activity, Award, BookOpen, FileJson2, Loader2, RotateCw, X } from "lucide-react";
import { useState } from "react";
import type {
  ActiveCitationPreview,
  ArenaRunRead,
  ArenaSide,
  ModelCatalogItem,
  RetrievalSnapshot,
  RetrievedChunk,
} from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import { describeActiveCustomizations, formatRetrievalModeShort } from "../../utils/pipelineConfig";
import { CopyButton } from "../ui/CopyButton";
import { Tooltip } from "../ui/Tooltip";
import { ExportEvalModal } from "./ExportEvalModal";
import { resolveModelDisplay } from "./ModelSelect";
import { StreamColumn } from "./StreamColumn";

function formatRetrievalTooltip(snapshot: RetrievalSnapshot): string {
  const { telemetry } = snapshot;
  const modeLabel = formatRetrievalModeShort(telemetry.retrieval_mode ?? "hybrid_rrf");
  const rerankPart = telemetry.reranker_enabled
    ? ` + ${formatDurationMs(telemetry.rerank_ms)} reranking`
    : " · reranking off";
  const tokensPart =
    telemetry.context_tokens && telemetry.context_tokens > 0
      ? ` · ${telemetry.context_tokens} context tokens`
      : "";
  return `${modeLabel} found passages in ${formatDurationMs(telemetry.total_ms)} (${formatDurationMs(telemetry.embed_ms)} reading question + ${formatDurationMs(telemetry.db_search_ms)} searching${rerankPart}${tokensPart}).`;
}

export interface RetryModelOverride {
  id: string;
  label: string;
}

interface ArenaRunCardProps {
  run: ArenaRunRead;
  documentFilename?: string;
  models?: ModelCatalogItem[];
  streaming: boolean;
  evaluating?: boolean;
  selected?: boolean;
  retryingSide?: ArenaSide | null;
  retryDisabled?: boolean;
  rerunDisabled?: boolean;
  fallbackModelA?: RetryModelOverride | null;
  fallbackModelB?: RetryModelOverride | null;
  onSelectRun?: () => void;
  onOpenTelemetry?: () => void;
  onRerun?: () => void;
  onRetrySide?: (runId: string, side: ArenaSide, overrideModel?: string) => void;
  onSelectCitation?: (preview: ActiveCitationPreview) => void;
}

export function ArenaRunCard({
  run,
  documentFilename = "document.md",
  models = [],
  streaming,
  evaluating = false,
  selected = false,
  retryingSide = null,
  retryDisabled = false,
  rerunDisabled = false,
  fallbackModelA = null,
  fallbackModelB = null,
  onSelectRun,
  onOpenTelemetry,
  onRerun,
  onRetrySide,
  onSelectCitation,
}: ArenaRunCardProps) {
  const [exportOpen, setExportOpen] = useState(false);
  const [selectedCite, setSelectedCite] = useState<{
    side: ArenaSide;
    num: number;
    chunk: RetrievedChunk | null;
  } | null>(null);

  function handleCitationClick(side: ArenaSide, citationNumber: number) {
    const snapshot = side === "b" && run.retrieval_b ? run.retrieval_b : run.retrieval_a;
    const chunk = snapshot.chunks[citationNumber - 1] ?? null;
    setSelectedCite({ side, num: citationNumber, chunk });
    onSelectRun?.();
    onSelectCitation?.({
      runId: run.id,
      side,
      citationIndex: citationNumber,
      chunk,
    });
  }

  const snapshotB = run.retrieval_b ?? run.retrieval_a;
  const strategyA = run.retrieval_a.telemetry.strategy || "index-a";
  const strategyB = run.retrieval_b?.telemetry.strategy || strategyA;
  const displayA = resolveModelDisplay(run.model_a, models);
  const displayB = resolveModelDisplay(run.model_b, models);
  const runDiffPills = describeActiveCustomizations(run.config_a, run.config_b);

  return (
    <article
      onClick={() => onSelectRun?.()}
      className={`space-y-3 rounded-2xl border p-4 transition ${
        selected
          ? "border-cyan-500/45 border-l-2 border-l-cyan-400 bg-slate-900/60 ring-1 ring-cyan-500/20"
          : "border-slate-800/90 bg-slate-900/35 hover:border-slate-700/80"
      }`}
    >
      <div className="flex flex-col gap-2 md:flex-row md:items-start md:justify-between md:gap-4">
        <p className="min-w-0 flex-1 text-base font-semibold text-slate-100">{run.query}</p>
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 text-xs">
          {selected && (
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="View scores, speed, and source passages for this run."
            >
              <button
                type="button"
                onClick={(event) => {
                  event.stopPropagation();
                  onOpenTelemetry?.();
                }}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-cyan-500/40 bg-cyan-500/15 px-2 py-0.5 font-medium text-cyan-200 transition hover:border-cyan-400/70 hover:bg-cyan-500/25"
              >
                <Activity className="h-3 w-3" />
                <span>Inspecting</span>
              </button>
            </Tooltip>
          )}
          {evaluating && !run.eval_result ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 font-medium text-indigo-200">
              <Loader2 className="h-3 w-3 animate-spin" />
              <span>Judging...</span>
            </span>
          ) : run.eval_result ? (
            <Tooltip
              align="right"
              position="bottom"
              content={run.eval_result.reasoning}
            >
              <span
                className={`inline-flex cursor-help items-center gap-1 rounded-full border px-2 py-0.5 font-medium ${
                  run.eval_result.winner === "a"
                    ? "border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
                    : run.eval_result.winner === "b"
                      ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-200"
                      : "border-slate-700 bg-slate-800/80 text-slate-200"
                }`}
              >
                <Award className="h-3 w-3" />
                <span>
                  {run.eval_result.winner === "a"
                    ? "Side A wins"
                    : run.eval_result.winner === "b"
                      ? "Side B wins"
                      : "Tie"}
                </span>
              </span>
            </Tooltip>
          ) : null}

          <Tooltip
            align="right"
            position="bottom"
            content={
              run.mode === "model_comparison"
                ? "Model A vs B — both AI models answered using the exact same passages."
                : run.mode === "strategy_comparison"
                  ? "Strategy A vs B — the same AI model answered using passages from two different splitting setups."
                  : "Pipeline Ablation — Side A and Side B tested different retrieval, prompt, or generation settings."
            }
          >
            <span className="cursor-help rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 font-medium text-slate-300">
              {run.mode === "model_comparison"
                ? "Model A vs B"
                : run.mode === "strategy_comparison"
                  ? "Strategy A vs B"
                  : "Pipeline Ablation"}
            </span>
          </Tooltip>
          <span className="font-mono text-slate-500">
            {new Date(run.created_at).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
            })}
          </span>
          {!streaming && (
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="Export this trial into tests/evals/golden_dataset.json format."
            >
              <button
                type="button"
                aria-label="Export Golden Eval Case"
                onClick={(event) => {
                  event.stopPropagation();
                  setExportOpen(true);
                }}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 font-medium text-slate-300 transition hover:border-indigo-500/45 hover:bg-indigo-500/10 hover:text-indigo-200"
              >
                <FileJson2 className="h-3 w-3" />
                <span>Export Eval</span>
              </button>
            </Tooltip>
          )}
          {onRerun && !streaming && (
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="Run this question again using your current A/B configuration."
            >
              <button
                type="button"
                disabled={rerunDisabled}
                aria-label="Re-run question with current configuration"
                onClick={(event) => {
                  event.stopPropagation();
                  onRerun();
                }}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 font-medium text-slate-300 transition hover:border-cyan-500/45 hover:bg-cyan-500/10 hover:text-cyan-200 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <RotateCw className="h-3 w-3" />
                <span>Rerun</span>
              </button>
            </Tooltip>
          )}
        </div>
      </div>

      {runDiffPills.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          {runDiffPills.map((pill) => (
            <span
              key={pill}
              className="rounded-full border border-cyan-500/25 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] text-cyan-200"
            >
              {pill}
            </span>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        <StreamColumn
          side="a"
          title={displayA.label}
          modelId={run.model_a}
          provider={displayA.provider}
          subtitle={`Strategy: ${strategyA} · ${run.retrieval_a.chunks.length} chunks`}
          retrievalTooltip={formatRetrievalTooltip(run.retrieval_a)}
          content={run.response_a}
          metrics={run.metrics_a}
          citationCheck={run.eval_result?.side_a.citation_check ?? null}
          maxCitationIndex={run.retrieval_a.chunks.length}
          streaming={streaming}
          retrying={retryingSide === "a"}
          retryDisabled={retryDisabled}
          retryModelLabel={fallbackModelA?.label ?? null}
          onRetry={onRetrySide ? () => onRetrySide(run.id, "a", fallbackModelA?.id) : undefined}
          onCitationClick={(num) => handleCitationClick("a", num)}
        />
        <StreamColumn
          side="b"
          title={displayB.label}
          modelId={run.model_b}
          provider={displayB.provider}
          subtitle={`Strategy: ${strategyB} · ${snapshotB.chunks.length} chunks`}
          retrievalTooltip={formatRetrievalTooltip(snapshotB)}
          content={run.response_b}
          metrics={run.metrics_b}
          citationCheck={run.eval_result?.side_b.citation_check ?? null}
          maxCitationIndex={snapshotB.chunks.length}
          streaming={streaming}
          retrying={retryingSide === "b"}
          retryDisabled={retryDisabled}
          retryModelLabel={fallbackModelB?.label ?? null}
          onRetry={onRetrySide ? () => onRetrySide(run.id, "b", fallbackModelB?.id) : undefined}
          onCitationClick={(num) => handleCitationClick("b", num)}
        />
      </div>

      {selectedCite && (
        <div className="rounded-xl border border-cyan-500/30 bg-slate-950/90 p-3.5 text-sm">
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-semibold text-cyan-200">
              <BookOpen className="h-4 w-4 text-cyan-400" />
              <span>
                Citation [{selectedCite.num}] (Side {selectedCite.side.toUpperCase()})
              </span>
              {selectedCite.chunk && (
                <span className="font-mono text-xs text-slate-400">
                  {selectedCite.chunk.page_number !== null
                    ? `Page ${selectedCite.chunk.page_number}`
                    : "No page"}
                  {selectedCite.chunk.section_path
                    ? ` · ${selectedCite.chunk.section_path}`
                    : ""}
                </span>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {selectedCite.chunk && (
                <CopyButton
                  text={selectedCite.chunk.content}
                  label={`Copy citation [${selectedCite.num}] text`}
                />
              )}
              <button
                type="button"
                onClick={(event) => {
                  event.stopPropagation();
                  setSelectedCite(null);
                }}
                aria-label="Close citation preview"
                className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
          {selectedCite.chunk ? (
            <p className="max-h-48 overflow-y-auto whitespace-pre-wrap text-sm leading-relaxed text-slate-300">
              {selectedCite.chunk.content}
            </p>
          ) : (
            <p className="text-xs text-rose-300">
              Out-of-range citation [{selectedCite.num}] — no matching chunk was retrieved.
            </p>
          )}
        </div>
      )}

      {exportOpen && (
        <ExportEvalModal
          run={run}
          documentFilename={documentFilename}
          onClose={() => setExportOpen(false)}
        />
      )}
    </article>
  );
}
