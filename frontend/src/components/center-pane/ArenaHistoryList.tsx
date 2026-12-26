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
  initialHydrating: boolean;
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
  initialHydrating,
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
    <div className="relative flex min-h-0 flex-1 flex-col">
      {initialHydrating && (
        <div
          role="status"
          aria-live="polite"
          className="absolute inset-0 z-10 flex items-center justify-center bg-[var(--bg-canvas)]"
        >
          <div className="inline-flex items-center gap-2.5 text-sm text-[var(--text-secondary)]">
            <Loader2 className="h-4 w-4 animate-spin text-[var(--accent-primary)]" />
            <span>Loading Arena run history...</span>
          </div>
        </div>
      )}
      <div
        ref={feedContainerRef}
        onScroll={onFeedScroll}
        className={`min-h-0 flex-1 overflow-y-auto px-7 py-3.5 transition-opacity duration-150 sm:px-6 ${
          initialHydrating ? "pointer-events-none opacity-0" : "opacity-100"
        }`}
      >
      <div className="mx-auto flex min-h-full w-full max-w-7xl flex-col space-y-3.5">
        {!hasReadyIndex && (
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-warning-soft)] px-4 py-3 text-sm text-[var(--status-warning)]">
            This document has no <span className="font-semibold">ready</span> index yet. Approve
            the Profiler configuration or wait for indexing to finish in the Left Pane.
          </div>
        )}

        {historyError && (
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-4 py-3 text-sm text-[var(--status-danger)]">
            {historyError}
          </div>
        )}

        {streamError && (
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-4 py-3 text-sm text-[var(--status-danger)]">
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
          <div className="flex items-center gap-2 py-6 text-sm text-[var(--text-secondary)]">
            <Loader2 className="h-4 w-4 animate-spin text-[var(--accent-primary)]" />
            <span>Loading Arena run history...</span>
          </div>
        ) : runs.length === 0 && !activeRun ? (
          <div className="flex min-h-[220px] flex-1 flex-col items-center justify-center text-center">
            <div className="max-w-md space-y-3 rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-6">
              <Columns2 className="mx-auto h-6 w-6 text-[var(--accent-primary)]" />
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                RAG Experiment &amp; Comparison Arena
              </h3>
              <p className="text-sm leading-relaxed text-[var(--text-secondary)]">
                Ask a grounded question about{" "}
                <span className="font-medium text-[var(--text-primary)]">{documentFilename}</span>{" "}
                to compare{" "}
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
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--accent-soft)] px-4 py-2 text-xs font-semibold text-[var(--accent-primary)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-50"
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
                <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1 text-xs text-[var(--text-secondary)]">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--accent-primary)]" />
                  <span>Loading older runs...</span>
                </div>
              ) : hasMoreRuns ? (
                <button
                  type="button"
                  onClick={onLoadOlderRuns}
                  className="cursor-pointer rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1 text-xs text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  Load older runs
                </button>
              ) : runs.length > ARENA_PAGE_SIZE ? (
                <span className="text-xs text-[var(--text-muted)]">Beginning of Arena history</span>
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
                      className="cursor-pointer rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1 text-xs text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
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
    </div>
  );
}
