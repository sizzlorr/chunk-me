import { BookOpen, X } from "lucide-react";
import { useState } from "react";
import type {
  ActiveCitationPreview,
  ArenaRunRead,
  ArenaSide,
  RetrievalSnapshot,
  RetrievedChunk,
} from "../../api/types";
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
  retryingSide?: ArenaSide | null;
  retryDisabled?: boolean;
  onRetrySide?: (runId: string, side: ArenaSide) => void;
  onSelectCitation?: (preview: ActiveCitationPreview) => void;
}

export function ArenaRunCard({
  run,
  streaming,
  retryingSide = null,
  retryDisabled = false,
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
    <article className="space-y-3 rounded-2xl border border-slate-800/90 bg-slate-900/35 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-sm font-medium text-slate-100">{run.query}</p>
        <div className="flex items-center gap-2 text-[10px]">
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
          streaming={streaming}
          retrying={retryingSide === "b"}
          retryDisabled={retryDisabled}
          onRetry={onRetrySide ? () => onRetrySide(run.id, "b") : undefined}
          onCitationClick={(num) => handleCitationClick("b", num)}
        />
      </div>

      {selectedCite && (
        <div className="rounded-xl border border-cyan-500/30 bg-slate-950/90 p-3 text-xs">
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-semibold text-cyan-200">
              <BookOpen className="h-3.5 w-3.5 text-cyan-400" />
              <span>
                Citation [{selectedCite.num}] (Side {selectedCite.side.toUpperCase()})
              </span>
              {selectedCite.chunk && (
                <span className="font-mono text-[10px] text-slate-400">
                  {selectedCite.chunk.page_number !== null
                    ? `Page ${selectedCite.chunk.page_number}`
                    : "No page"}
                  {selectedCite.chunk.section_path
                    ? ` · ${selectedCite.chunk.section_path}`
                    : ""}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setSelectedCite(null)}
              aria-label="Close citation preview"
              className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          {selectedCite.chunk ? (
            <p className="max-h-36 overflow-y-auto whitespace-pre-wrap text-[11px] leading-relaxed text-slate-300">
              {selectedCite.chunk.content}
            </p>
          ) : (
            <p className="text-[11px] text-rose-300">
              Out-of-range citation [{selectedCite.num}] — no matching chunk was retrieved.
            </p>
          )}
        </div>
      )}
    </article>
  );
}
