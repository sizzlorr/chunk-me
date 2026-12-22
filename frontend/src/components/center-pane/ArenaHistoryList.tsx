import { Columns2, Loader2, Sparkles } from "lucide-react";
import type { Dispatch, RefObject, SetStateAction, UIEvent } from "react";
import type {
  ActiveCitationPreview,
  ArenaMode,
  ArenaRunRead,
  ArenaSide,
  ModelCatalogItem,
} from "../../api/types";
import { ArenaBatchGroupCard } from "./ArenaBatchGroupCard";
import { ArenaFeedDivider } from "./ArenaFeedDivider";
import { ArenaRunCard, type RetryModelOverride } from "./ArenaRunCard";
import type { ArenaFeedEntry } from "./arenaFeedGroups";
import type { BatchQueueItem, BatchRunnerStatus } from "./BatchRunnerPanel";
import { BatchScorecard } from "./BatchScorecard";
import { ARENA_PAGE_SIZE } from "./useArenaHistory";

function isUnavailableModelError(errorMessage: string | null): boolean {
  if (!errorMessage) {
    return false;
  }
  const lower = errorMessage.toLowerCase();
  return (
    lower.includes("404") ||
    lower.includes("not_found") ||
    lower.includes("no longer available")
  );
}

function getFallbackRetryModel(
  models: ModelCatalogItem[],
  runModel: string,
  errorMessage: string | null,
  selectedModelId: string
): RetryModelOverride | null {
  if (!selectedModelId || selectedModelId === runModel) {
    return null;
  }
  const stillInCatalog = models.some((m) => m.id === runModel && m.available);
  if (stillInCatalog && !isUnavailableModelError(errorMessage)) {
    return null;
  }
  const replacement = models.find((m) => m.id === selectedModelId && m.available);
  if (!replacement) {
    return null;
  }
  return {
    id: replacement.id,
    label: replacement.label.replace(/\s*\(OpenRouter\)\s*$/i, ""),
  };
}

interface ArenaHistoryListProps {
  documentFilename: string;
  mode: ArenaMode;
  models: ModelCatalogItem[];
  indexNameById?: ReadonlyMap<string, string>;
  hasReadyIndex: boolean;
  runs: ArenaRunRead[];
  activeRun: ArenaRunRead | null;
  feedEntries: ArenaFeedEntry[];
  batchIdsInFeed: string[];
  loadingRuns: boolean;
  loadingMoreRuns: boolean;
  hasMoreRuns: boolean;
  historyError: string | null;
  streamError: string | null;
  streaming: boolean;
  evaluating: boolean;
  retryingTarget: { runId: string; side: ArenaSide } | null;
  deletingRunId: string | null;
  selectedRunId: string | null;
  modelA: string;
  modelB: string;
  sideALabel: string;
  sideBLabel: string;
  isBatchBusy: boolean;
  isConfigValid: boolean;
  suggestLoading: boolean;
  scorecardVisible: boolean;
  batchItems: BatchQueueItem[];
  batchStatus: BatchRunnerStatus;
  expandedRunIds: Set<string>;
  expandedBatchIds: Set<string>;
  setExpandedRunIds: Dispatch<SetStateAction<Set<string>>>;
  setExpandedBatchIds: Dispatch<SetStateAction<Set<string>>>;
  feedContainerRef: RefObject<HTMLDivElement | null>;
  topSentinelRef: RefObject<HTMLDivElement | null>;
  feedBottomRef: RefObject<HTMLDivElement | null>;
  onFeedScroll: (event: UIEvent<HTMLDivElement>) => void;
  onLoadOlderRuns: () => void;
  onToggleRunExpanded: (runId: string) => void;
  onToggleBatchExpanded: (batchId: string) => void;
  onSelectRun?: (runId: string | null) => void;
  onSelectBatchRun: (runId: string) => void;
  onOpenTelemetry?: () => void;
  onOpenSaveReport: () => void;
  onDismissScorecard: () => void;
  onSuggestQuestions: () => void;
  onRerunQuery: (query: string) => void;
  onInspectConfig?: (run: ArenaRunRead) => void;
  onRequestDeleteRun: (runId: string, queryPreview: string) => void;
  onRetrySide: (runId: string, side: ArenaSide, overrideModel?: string) => void;
  onSelectCitation?: (preview: ActiveCitationPreview | null) => void;
}

export function ArenaHistoryList({
  documentFilename,
  mode,
  models,
  indexNameById,
  hasReadyIndex,
  runs,
  activeRun,
  feedEntries,
  batchIdsInFeed,
  loadingRuns,
  loadingMoreRuns,
  hasMoreRuns,
  historyError,
  streamError,
  streaming,
  evaluating,
  retryingTarget,
  deletingRunId,
  selectedRunId,
  modelA,
  modelB,
  sideALabel,
  sideBLabel,
  isBatchBusy,
  isConfigValid,
  suggestLoading,
  scorecardVisible,
  batchItems,
  batchStatus,
  expandedRunIds,
  expandedBatchIds,
  setExpandedRunIds,
  setExpandedBatchIds,
  feedContainerRef,
  topSentinelRef,
  feedBottomRef,
  onFeedScroll,
  onLoadOlderRuns,
  onToggleRunExpanded,
  onToggleBatchExpanded,
  onSelectRun,
  onSelectBatchRun,
  onOpenTelemetry,
  onOpenSaveReport,
  onDismissScorecard,
  onSuggestQuestions,
  onRerunQuery,
  onInspectConfig,
  onRequestDeleteRun,
  onRetrySide,
  onSelectCitation,
}: ArenaHistoryListProps) {
  return (
    <div
      ref={feedContainerRef}
      onScroll={onFeedScroll}
      className="min-h-0 flex-1 overflow-y-auto px-5 py-3.5 lg:px-6"
    >
      <div className="mx-auto flex min-h-full w-full max-w-7xl flex-col space-y-4">
        {!hasReadyIndex && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 px-4 py-3 text-sm text-amber-200">
            This document has no <span className="font-semibold">ready</span> index yet. Approve
            the Profiler configuration or wait for indexing to finish in the Left Pane.
          </div>
        )}

        {historyError && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200">
            {historyError}
          </div>
        )}

        {streamError && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200">
            {streamError}
          </div>
        )}

        {scorecardVisible && (
          <BatchScorecard
            documentFilename={documentFilename}
            mode={mode}
            sideALabel={sideALabel}
            sideBLabel={sideBLabel}
            items={batchItems}
            batchStatus={batchStatus}
            selectedRunId={selectedRunId}
            onSelectRun={onSelectBatchRun}
            onOpenSaveReport={onOpenSaveReport}
            onDismiss={onDismissScorecard}
          />
        )}

        {loadingRuns && runs.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
            <span>Loading Arena run history...</span>
          </div>
        ) : runs.length === 0 && !activeRun ? (
          <div className="flex min-h-[220px] flex-1 flex-col items-center justify-center text-center">
            <div className="max-w-md space-y-3 rounded-2xl border border-dashed border-slate-800/90 bg-slate-900/25 p-6">
              <Columns2 className="mx-auto h-6 w-6 text-cyan-400/80" />
              <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-200">
                RAG Experiment &amp; Comparison Arena
              </h3>
              <p className="text-sm leading-relaxed text-slate-400">
                Ask a grounded question about{" "}
                <span className="text-slate-200">{documentFilename}</span> to compare{" "}
                {mode === "model_comparison"
                  ? "two models over shared retrieval"
                  : mode === "strategy_comparison"
                    ? "two chunking strategies side-by-side"
                    : "Side A and Side B pipeline settings side-by-side"}
                .
              </p>
              {hasReadyIndex && (
                <div className="pt-1">
                  <button
                    type="button"
                    disabled={suggestLoading}
                    onClick={onSuggestQuestions}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/40 bg-cyan-500/15 px-3.5 py-2 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/25 disabled:opacity-50"
                  >
                    {suggestLoading ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5" />
                    )}
                    <span>{suggestLoading ? "Generating..." : "Suggest Questions"}</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        ) : (
          <>
            <div ref={topSentinelRef} className="flex flex-wrap items-center justify-center gap-2">
              {loadingMoreRuns ? (
                <div className="inline-flex items-center gap-2 rounded-full border border-slate-800 bg-slate-900/70 px-3 py-1 text-xs text-slate-400">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400" />
                  <span>Loading older runs...</span>
                </div>
              ) : hasMoreRuns ? (
                <button
                  type="button"
                  onClick={onLoadOlderRuns}
                  className="rounded-full border border-slate-800 bg-slate-900/60 px-3 py-1 text-xs text-slate-400 transition hover:border-slate-700 hover:text-slate-200"
                >
                  Load older runs
                </button>
              ) : runs.length > ARENA_PAGE_SIZE ? (
                <span className="text-xs text-slate-600">Beginning of Arena history</span>
              ) : null}
              {runs.length > 1 &&
                (() => {
                  const allRunsExpanded =
                    runs.every((r) => expandedRunIds.has(r.id)) &&
                    batchIdsInFeed.every((id) => expandedBatchIds.has(id));
                  return (
                    <button
                      type="button"
                      onClick={() => {
                        if (allRunsExpanded) {
                          setExpandedRunIds(new Set());
                          setExpandedBatchIds(new Set());
                        } else {
                          setExpandedRunIds(new Set(runs.map((r) => r.id)));
                          setExpandedBatchIds(new Set(batchIdsInFeed));
                        }
                      }}
                      className="rounded-full border border-slate-800 bg-slate-900/60 px-3 py-1 text-xs text-slate-400 transition hover:border-cyan-500/40 hover:text-cyan-200"
                    >
                      {allRunsExpanded ? "Collapse all" : `Expand all (${runs.length})`}
                    </button>
                  );
                })()}
            </div>

            {feedEntries.map((entry) => {
              const renderRunCard = (
                run: ArenaRunRead,
                runNumber: number,
                isRunStreaming: boolean,
                batchPositionLabel?: string
              ) => (
                <div key={run.id} data-run-id={run.id}>
                  <ArenaRunCard
                    run={run}
                    documentFilename={documentFilename}
                    models={models}
                    indexNameById={indexNameById}
                    runNumber={runNumber}
                    batchPositionLabel={batchPositionLabel}
                    streaming={isRunStreaming && streaming}
                    evaluating={
                      isRunStreaming ? evaluating : retryingTarget?.runId === run.id && evaluating
                    }
                    selected={selectedRunId === run.id}
                    collapsed={isRunStreaming ? false : !expandedRunIds.has(run.id)}
                    onToggleCollapse={isRunStreaming ? undefined : () => onToggleRunExpanded(run.id)}
                    retryingSide={
                      !isRunStreaming && retryingTarget?.runId === run.id
                        ? retryingTarget.side
                        : null
                    }
                    retryDisabled={streaming || isBatchBusy}
                    rerunDisabled={streaming || evaluating || isBatchBusy || !isConfigValid}
                    deleting={deletingRunId === run.id}
                    deleteDisabled={
                      streaming || evaluating || isBatchBusy || deletingRunId !== null
                    }
                    fallbackModelA={getFallbackRetryModel(
                      models,
                      run.model_a,
                      run.metrics_a.error,
                      modelA
                    )}
                    fallbackModelB={getFallbackRetryModel(
                      models,
                      run.model_b,
                      run.metrics_b.error,
                      modelB
                    )}
                    onSelectRun={() => onSelectRun?.(run.id)}
                    onOpenTelemetry={onOpenTelemetry}
                    onRerun={isRunStreaming ? undefined : () => onRerunQuery(run.query)}
                    onInspectConfig={
                      isRunStreaming || !onInspectConfig ? undefined : () => onInspectConfig(run)
                    }
                    onDelete={
                      isRunStreaming
                        ? undefined
                        : () => {
                            const trimmed = run.query.trim();
                            const preview =
                              trimmed.length > 120
                                ? `${trimmed.slice(0, 117).trimEnd()}...`
                                : trimmed;
                            onRequestDeleteRun(run.id, preview);
                          }
                    }
                    onRetrySide={isRunStreaming ? undefined : onRetrySide}
                    onSelectCitation={onSelectCitation}
                  />
                </div>
              );

              return (
                <div key={entry.key} className="space-y-3">
                  {entry.showDivider && (
                    <ArenaFeedDivider setup={entry.setup} reason={entry.dividerReason} />
                  )}
                  {entry.kind === "batch" ? (
                    <ArenaBatchGroupCard
                      batchId={entry.batchId}
                      queryCount={entry.runs.length}
                      stats={entry.stats}
                      setup={entry.setup}
                      expanded={expandedBatchIds.has(entry.batchId)}
                      allChildrenExpanded={entry.runs.every(
                        (item) => item.isStreaming || expandedRunIds.has(item.run.id)
                      )}
                      onToggleExpanded={() => onToggleBatchExpanded(entry.batchId)}
                      onToggleAllChildren={() => {
                        const completedIds = entry.runs
                          .filter((item) => !item.isStreaming)
                          .map((item) => item.run.id);
                        const allExpanded = completedIds.every((id) => expandedRunIds.has(id));
                        setExpandedRunIds((prev) => {
                          const next = new Set(prev);
                          for (const id of completedIds) {
                            if (allExpanded) next.delete(id);
                            else next.add(id);
                          }
                          return next;
                        });
                      }}
                    >
                      {entry.runs.map((item, idx) =>
                        renderRunCard(
                          item.run,
                          item.runNumber,
                          item.isStreaming,
                          `Q${(item.run.batch_index ?? idx) + 1}/${entry.stats.expectedSize}`
                        )
                      )}
                    </ArenaBatchGroupCard>
                  ) : (
                    renderRunCard(entry.run, entry.runNumber, entry.isStreaming)
                  )}
                </div>
              );
            })}
          </>
        )}
        <div ref={feedBottomRef} />
      </div>
    </div>
  );
}
