import { Award, BookOpen, Loader2, X } from "lucide-react";
import { useState } from "react";
import type {
  ActiveCitationPreview,
  ArenaRunRead,
  ArenaSide,
  RetrievalSnapshot,
  RetrievedChunk,
} from "../../api/types";
import { CopyButton } from "../ui/CopyButton";
import { Tooltip } from "../ui/Tooltip";
import { StreamColumn } from "./StreamColumn";

function formatRetrievalTooltip(snapshot: RetrievalSnapshot): string {
  const { telemetry } = snapshot;
  const rerankPart = telemetry.reranker_enabled
    ? ` + ${Math.round(telemetry.rerank_ms)}ms FlashRank rerank`
    : " (reranker off)";
  return `Hybrid retrieval took ${Math.round(telemetry.total_ms)}ms (${Math.round(telemetry.embed_ms)}ms embed + ${Math.round(telemetry.db_search_ms)}ms RRF search${rerankPart}).`;
}

interface ArenaRunCardProps {
  run: ArenaRunRead;
  streaming: boolean;
  evaluating?: boolean;
  selected?: boolean;
  retryingSide?: ArenaSide | null;
  retryDisabled?: boolean;
  onSelectRun?: () => void;
  onRetrySide?: (runId: string, side: ArenaSide) => void;
  onSelectCitation?: (preview: ActiveCitationPreview) => void;
}

export function ArenaRunCard({
  run,
  streaming,
  evaluating = false,
  selected = false,
  retryingSide = null,
  retryDisabled = false,
  onSelectRun,
  onRetrySide,
  onSelectCitation,
}: ArenaRunCardProps) {
  const [selectedCite, setSelectedCite] = useState<{
    side: ArenaSide;
    num: number;
    chunk: RetrievedChunk | null;
  } | null>(null);

  function handleCitationClick(side: ArenaSide, citationNumber: number) {
    const snapshot =
      side === "b" && run.mode === "strategy_comparison" && run.retrieval_b
        ? run.retrieval_b
        : run.retrieval_a;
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

  const snapshotB =
    run.mode === "strategy_comparison" && run.retrieval_b ? run.retrieval_b : run.retrieval_a;
  const strategyA = run.retrieval_a.telemetry.strategy || "index-a";
  const strategyB =
    run.mode === "strategy_comparison"
      ? run.retrieval_b?.telemetry.strategy || "index-b"
      : strategyA;

  return (
    <article
      onClick={() => onSelectRun?.()}
      className={`space-y-3 rounded-2xl border p-4 transition ${
        selected
          ? "border-cyan-500/45 bg-slate-900/55 ring-1 ring-cyan-500/20"
          : "border-slate-800/90 bg-slate-900/35 hover:border-slate-700/80"
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-[15px] font-semibold text-slate-100">{run.query}</p>
        <div className="flex flex-wrap items-center gap-2 text-xs">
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
                ? "Model A vs B — both models answered using the exact same retrieved document chunks."
                : "Strategy A vs B — the same model answered using chunks retrieved from two different indexing strategies."
            }
          >
            <span className="cursor-help rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 font-medium text-slate-300">
              {run.mode === "model_comparison" ? "Model A vs B" : "Strategy A vs B"}
            </span>
          </Tooltip>
          <span className="font-mono text-slate-500">
            {new Date(run.created_at).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
            })}
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        <StreamColumn
          side="a"
          title={run.model_a}
          subtitle={`Strategy: ${strategyA} · ${run.retrieval_a.chunks.length} chunks`}
          retrievalTooltip={formatRetrievalTooltip(run.retrieval_a)}
          content={run.response_a}
          metrics={run.metrics_a}
          citationCheck={run.eval_result?.side_a.citation_check ?? null}
          maxCitationIndex={run.retrieval_a.chunks.length}
          streaming={streaming}
          retrying={retryingSide === "a"}
          retryDisabled={retryDisabled}
          onRetry={onRetrySide ? () => onRetrySide(run.id, "a") : undefined}
          onCitationClick={(num) => handleCitationClick("a", num)}
        />
        <StreamColumn
          side="b"
          title={run.model_b}
          subtitle={`Strategy: ${strategyB} · ${snapshotB.chunks.length} chunks`}
          retrievalTooltip={formatRetrievalTooltip(snapshotB)}
          content={run.response_b}
          metrics={run.metrics_b}
          citationCheck={run.eval_result?.side_b.citation_check ?? null}
          maxCitationIndex={snapshotB.chunks.length}
          streaming={streaming}
          retrying={retryingSide === "b"}
          retryDisabled={retryDisabled}
          onRetry={onRetrySide ? () => onRetrySide(run.id, "b") : undefined}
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
    </article>
  );
}
