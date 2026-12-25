import { ArrowUp, Columns2, Loader2, Square } from "lucide-react";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type FormEvent,
  type KeyboardEvent,
  type SetStateAction,
} from "react";
import type {
  ActiveCitationPreview,
  ArenaRunRead,
  ConfigPreset,
  DocumentSummary,
  SessionRole,
} from "../../api/types";
import { getEffectiveDocumentInstructions } from "../../utils/docInstructions";
import { ConfirmModal } from "../ui/ConfirmModal";
import { ArenaControls } from "./ArenaControls";
import { ArenaHistoryList } from "./ArenaHistoryList";
import { BatchRunnerPanel, type BatchQueueItem } from "./BatchRunnerPanel";
import { PipelineConfigDrawer } from "./PipelineConfigDrawer";
import { RunConfigModal } from "./RunConfigModal";
import { SaveBenchmarkReportModal } from "./SaveBenchmarkReportModal";
import { SuggestedQuestionsBar } from "./SuggestedQuestionsBar";
import { useArenaConfig } from "./useArenaConfig";
import { useArenaHistory } from "./useArenaHistory";
import { useArenaStream } from "./useArenaStream";
import { useBatchExecution } from "./useBatchExecution";
import { useSuggestedQuestions } from "./useSuggestedQuestions";

export type ArenaOpenDrawer = "none" | "config" | "batch";

type PendingArenaConfirm =
  | { kind: "clear_history"; filename: string; runCount: number }
  | { kind: "delete_run"; runId: string; queryPreview: string };

interface CenterArenaPaneProps {
  isVisible?: boolean;
  documentsLoading?: boolean;
  selectedDocument: DocumentSummary | null;
  selectedRunId?: string | null;
  demoInstructionsVersion?: number;
  authRole?: SessionRole;
  pipelinePresets?: ConfigPreset[];
  onPresetsChanged?: () => void;
  indexNameById?: ReadonlyMap<string, string>;
  openDrawer: ArenaOpenDrawer;
  onOpenDrawerChange: Dispatch<SetStateAction<ArenaOpenDrawer>>;
  onSelectRun?: (runId: string | null) => void;
  onOpenTelemetry?: () => void;
  onRunsChange?: (
    runs: ArenaRunRead[],
    activeRun: ArenaRunRead | null,
    evaluating: boolean
  ) => void;
  onSelectCitation?: (preview: ActiveCitationPreview | null) => void;
  onOpenResultReport?: (idOrSlug: string) => void;
}

export function CenterArenaPane({
  isVisible = true,
  documentsLoading = false,
  selectedDocument,
  selectedRunId = null,
  demoInstructionsVersion = 0,
  authRole = "demo",
  pipelinePresets = [],
  onPresetsChanged,
  indexNameById,
  openDrawer,
  onOpenDrawerChange: setOpenDrawer,
  onSelectRun,
  onOpenTelemetry,
  onRunsChange,
  onSelectCitation,
  onOpenResultReport,
}: CenterArenaPaneProps) {
  const [query, setQuery] = useState("");
  const [pendingConfirm, setPendingConfirm] = useState<PendingArenaConfirm | null>(null);
  const [saveReportOpen, setSaveReportOpen] = useState(false);
  const [inspectedConfigRun, setInspectedConfigRun] = useState<ArenaRunRead | null>(null);
  const composerInputRef = useRef<HTMLTextAreaElement | null>(null);

  const selectedDocumentId = selectedDocument?.id ?? null;

  useEffect(() => {
    setInspectedConfigRun(null);
  }, [selectedDocumentId]);

  useEffect(() => {
    if (!isVisible) {
      setPendingConfirm(null);
      setSaveReportOpen(false);
      setInspectedConfigRun(null);
    }
  }, [isVisible]);

  useEffect(() => {
    const el = composerInputRef.current;
    if (!el) {
      return;
    }
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 144)}px`;
  }, [query]);

  const indexIdsKey = (selectedDocument?.indexes ?? [])
    .map((idx) => idx.id)
    .sort()
    .join(",");

  const configOpen = openDrawer === "config";
  const batchOpen = openDrawer === "batch";

  const {
    streaming,
    evaluating,
    retryingTarget,
    activeRun,
    streamError,
    startStream,
    retrySide,
    abortStream,
    clearActiveRun,
  } = useArenaStream();

  const activeDocInstructions = useMemo(
    () => (demoInstructionsVersion >= 0 ? getEffectiveDocumentInstructions(selectedDocument) : ""),
    [selectedDocument, demoInstructionsVersion]
  );
  const cfg = useArenaConfig(selectedDocument, activeDocInstructions);
  const suggestions = useSuggestedQuestions(selectedDocumentId);
  const history = useArenaHistory({
    isVisible,
    selectedDocumentId,
    selectedRunId,
    indexIdsKey,
    models: cfg.models,
    indexNameById,
    mode: cfg.mode,
    configA: cfg.configA,
    configB: cfg.configB,
    judgeModel: cfg.judgeModel,
    runEval: cfg.runEval,
    activeRun,
    streaming,
    evaluating,
    retrySide,
    clearActiveRun,
    onSelectRun,
    onRunsChange,
    onSelectCitation,
  });

  const batch = useBatchExecution({
    selectedDocumentId,
    hasReadyIndex: cfg.readyIndexes.length > 0,
    isConfigValid: cfg.isConfigValid,
    streaming,
    buildArenaRequest: cfg.buildArenaRequest,
    startStream,
    abortStream,
    onRunCompleted: history.appendCompletedRun,
    onCloseBatchDrawer: () => {
      setSaveReportOpen(false);
      setOpenDrawer((prev) => (prev === "batch" ? "none" : prev));
    },
  });

  async function submitQuery(overrideQuery?: string) {
    if (!selectedDocument || streaming) {
      return;
    }
    const trimmed = (overrideQuery ?? query).trim();
    const requestPayload = trimmed ? cfg.buildArenaRequest(trimmed) : null;
    if (!requestPayload) {
      return;
    }
    if (overrideQuery === undefined) {
      setQuery("");
    }
    await startStream(requestPayload, { onComplete: history.appendCompletedRun });
  }

  async function handleLoadSuggestionsIntoBatch() {
    const res = await suggestions.fetchSuggestions(false);
    if (!res || res.questions.length === 0) {
      return;
    }
    const nextItems: BatchQueueItem[] = res.questions.map((item, idx) => ({
      id: `${Date.now()}-${idx}`,
      query: item.question,
      expectedFacts: [],
      expectAbstention: item.category === "abstention_probe",
      status: "pending",
    }));
    batch.loadItems(nextItems);
    setOpenDrawer("batch");
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitQuery();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitQuery();
    }
  }

  const canSend =
    Boolean(selectedDocument) &&
    cfg.readyIndexes.length > 0 &&
    Boolean(query.trim()) &&
    cfg.isConfigValid;

  if (!selectedDocument) {
    if (documentsLoading) {
      return (
        <section className="flex h-full flex-col items-center justify-center bg-transparent px-7 py-6 sm:px-6">
          <div
            role="status"
            aria-live="polite"
            className="inline-flex items-center gap-2.5 text-sm text-[var(--text-secondary)]"
          >
            <Loader2 className="h-4 w-4 animate-spin text-[var(--accent-primary)]" />
            <span>Loading Arena...</span>
          </div>
        </section>
      );
    }
    return (
      <section className="flex h-full flex-col items-center justify-center bg-transparent px-7 py-6 text-center sm:px-6">
        <div className="max-w-md space-y-2.5 rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-6">
          <Columns2 className="mx-auto h-7 w-7 text-[var(--accent-primary)]" />
          <h2 className="text-base font-semibold text-[var(--text-primary)]">
            Select or Upload a Document
          </h2>
          <p className="text-sm leading-relaxed text-[var(--text-secondary)]">
            Choose one of the pre-indexed demo documents or upload your own file in the Left Pane to
            run side-by-side RAG evaluations.
          </p>
        </div>
      </section>
    );
  }

  function openSaveReportModal() {
    if (!selectedDocument || batch.completedBatchItems.length === 0) {
      return;
    }
    setSaveReportOpen(true);
  }

  return (
    <section className="flex h-full min-h-0 flex-col bg-transparent">
      <ArenaControls
        models={cfg.models}
        readyIndexes={cfg.readyIndexes}
        mode={cfg.mode}
        indexAId={cfg.indexAId}
        indexBId={cfg.indexBId}
        modelA={cfg.modelA}
        modelB={cfg.modelB}
        configA={cfg.configA}
        configB={cfg.configB}
        disabled={streaming || batch.isBatchBusy}
        runCount={history.runs.length}
        clearingHistory={history.clearingHistory}
        configOpen={configOpen}
        onConfigOpenChange={(open) =>
          setOpenDrawer((prev) => (open ? "config" : prev === "config" ? "none" : prev))
        }
        batchOpen={batchOpen}
        batchBadge={batch.batchBadge}
        hasDocumentInstructions={activeDocInstructions.length > 0}
        onToggleDocRules={() => {
          const anyActive =
            (cfg.configA.use_custom_instructions ?? true) ||
            (cfg.mode === "ablation" && (cfg.configB.use_custom_instructions ?? true));
          const next = !anyActive;
          cfg.setConfigA({ ...cfg.configA, use_custom_instructions: next });
          cfg.setConfigB({ ...cfg.configB, use_custom_instructions: next });
        }}
        onToggleBatch={() => setOpenDrawer((prev) => (prev === "batch" ? "none" : "batch"))}
        onClearHistory={() => {
          if (!selectedDocument || history.runs.length === 0) {
            return;
          }
          setPendingConfirm({
            kind: "clear_history",
            filename: selectedDocument.filename,
            runCount: history.runs.length,
          });
        }}
      />

      <div className="relative flex min-h-0 flex-1 flex-col">
        {openDrawer !== "none" && (
          <>
            <div
              aria-hidden="true"
              onClick={() => setOpenDrawer("none")}
              className="absolute inset-0 z-20 bg-[var(--bg-scrim)] backdrop-blur-[2px]"
            />
            <div className="pointer-events-none absolute inset-0 z-[25] flex flex-col px-4 py-2.5 lg:px-6">
              <div className="pointer-events-auto mx-auto flex min-h-0 w-full max-w-7xl flex-1 flex-col">
                {configOpen && (
                  <PipelineConfigDrawer
                    mode={cfg.mode}
                    onModeChange={cfg.handleModeChange}
                    configA={cfg.configA}
                    configB={cfg.configB}
                    onChangeA={(next) => {
                      cfg.setConfigA(next);
                      if (cfg.mode !== "ablation") {
                        cfg.setConfigB({ ...next });
                      }
                    }}
                    onChangeB={(next) => {
                      if (cfg.mode === "ablation") {
                        cfg.setConfigB(next);
                      } else {
                        cfg.setConfigA({ ...next });
                        cfg.setConfigB(next);
                      }
                    }}
                    readyIndexes={cfg.readyIndexes}
                    indexAId={cfg.indexAId}
                    indexBId={cfg.indexBId}
                    onIndexAChange={(id) => {
                      if (cfg.mode === "strategy_comparison") {
                        if (id === cfg.indexBId) cfg.setIndexBId(cfg.indexAId);
                        cfg.setIndexAId(id);
                      } else {
                        cfg.setIndexAId(id);
                        cfg.setIndexBId(id);
                      }
                    }}
                    onIndexBChange={(id) => {
                      if (cfg.mode === "strategy_comparison") {
                        if (id === cfg.indexAId) cfg.setIndexAId(cfg.indexBId);
                        cfg.setIndexBId(id);
                      } else {
                        cfg.setIndexAId(id);
                        cfg.setIndexBId(id);
                      }
                    }}
                    models={cfg.models}
                    modelA={cfg.modelA}
                    modelB={cfg.modelB}
                    judgeModel={cfg.judgeModel}
                    runEval={cfg.runEval}
                    onModelAChange={(id) => {
                      cfg.setModelA(id);
                      if (cfg.mode !== "model_comparison") cfg.setModelB(id);
                    }}
                    onModelBChange={(id) => {
                      if (cfg.mode === "model_comparison") {
                        cfg.setModelB(id);
                      } else {
                        cfg.setModelA(id);
                        cfg.setModelB(id);
                      }
                    }}
                    onJudgeModelChange={cfg.setJudgeModel}
                    onRunEvalChange={cfg.setRunEval}
                    disabled={streaming || batch.isBatchBusy}
                    pipelinePresets={pipelinePresets}
                    authRole={authRole}
                    onPresetsChanged={onPresetsChanged}
                    onClose={() => setOpenDrawer("none")}
                  />
                )}
                {batchOpen && (
                  <BatchRunnerPanel
                    documentFilename={selectedDocument.filename}
                    items={batch.batchItems}
                    batchStatus={batch.batchStatus}
                    currentIndex={batch.batchCurrentIndex}
                    pacingSeconds={batch.batchPacing}
                    countdownSeconds={batch.batchCountdown}
                    runEval={cfg.runEval}
                    pauseReason={batch.batchPauseReason}
                    isConfigValid={cfg.isConfigValid}
                    hasReadyIndex={cfg.readyIndexes.length > 0}
                    suggestLoading={suggestions.suggestLoading}
                    onReplaceItems={batch.replaceBatchItems}
                    onPacingChange={batch.setBatchPacing}
                    onRunEvalChange={cfg.setRunEval}
                    onUseSuggestions={() => void handleLoadSuggestionsIntoBatch()}
                    onStartBatch={batch.handleStartBatch}
                    onPauseBatch={batch.handlePauseBatch}
                    onResumeBatch={batch.handleResumeBatch}
                    onSkipCurrent={batch.handleSkipCurrentBatchItem}
                    onStopBatch={batch.handleStopBatch}
                    onOpenSaveReport={openSaveReportModal}
                    onClose={() => setOpenDrawer((prev) => (prev === "batch" ? "none" : prev))}
                  />
                )}
              </div>
            </div>
          </>
        )}

        <ArenaHistoryList
          documentFilename={selectedDocument.filename}
          mode={cfg.mode}
          models={cfg.models}
          indexNameById={indexNameById}
          hasReadyIndex={cfg.readyIndexes.length > 0}
          runs={history.runs}
          activeRun={activeRun}
          feedEntries={history.feedEntries}
          batchIdsInFeed={history.batchIdsInFeed}
          loadingRuns={history.loadingRuns}
          initialHydrating={history.initialHydrating}
          loadingMoreRuns={history.loadingMoreRuns}
          hasMoreRuns={history.hasMoreRuns}
          historyError={history.historyError}
          streamError={streamError}
          streaming={streaming}
          evaluating={evaluating}
          retryingTarget={retryingTarget}
          deletingRunId={history.deletingRunId}
          selectedRunId={selectedRunId}
          modelA={cfg.modelA}
          modelB={cfg.modelB}
          sideALabel={cfg.sideALabel}
          sideBLabel={cfg.sideBLabel}
          isBatchBusy={batch.isBatchBusy}
          isConfigValid={cfg.isConfigValid}
          suggestLoading={suggestions.suggestLoading}
          scorecardVisible={batch.scorecardVisible}
          batchItems={batch.batchItems}
          batchStatus={batch.batchStatus}
          expandedRunIds={history.expandedRunIds}
          expandedBatchIds={history.expandedBatchIds}
          setExpandedRunIds={history.setExpandedRunIds}
          setExpandedBatchIds={history.setExpandedBatchIds}
          feedContainerRef={history.feedContainerRef}
          topSentinelRef={history.topSentinelRef}
          feedBottomRef={history.feedBottomRef}
          onFeedScroll={history.handleFeedScroll}
          onLoadOlderRuns={() => void history.loadOlderRuns()}
          onToggleRunExpanded={history.toggleRunExpanded}
          onToggleBatchExpanded={history.toggleBatchExpanded}
          onSelectRun={onSelectRun}
          onSelectBatchRun={history.handleSelectBatchRun}
          onOpenTelemetry={onOpenTelemetry}
          onOpenSaveReport={openSaveReportModal}
          onDismissScorecard={() => batch.setScorecardVisible(false)}
          onSuggestQuestions={() => void suggestions.fetchSuggestions(false)}
          onRerunQuery={(q) => void submitQuery(q)}
          onInspectConfig={setInspectedConfigRun}
          onRequestDeleteRun={(runId, queryPreview) =>
            setPendingConfirm({ kind: "delete_run", runId, queryPreview })
          }
          onRetrySide={history.handleRetrySide}
          onSelectCitation={onSelectCitation}
        />

        <form
          onSubmit={handleSubmit}
          className="shrink-0 bg-transparent px-4 pb-3.5 pt-2 lg:px-6"
        >
          <div className="mx-auto w-full max-w-4xl space-y-2">
            <SuggestedQuestionsBar
              hasReadyIndex={cfg.readyIndexes.length > 0}
              isBatchBusy={batch.isBatchBusy}
              runEval={cfg.runEval}
              activeSuggestions={suggestions.activeSuggestions}
              suggestionsOpen={suggestions.suggestionsOpen}
              suggestLoading={suggestions.suggestLoading}
              suggestError={suggestions.suggestError}
              onDismissError={() => suggestions.setSuggestError(null)}
              onToggleOpen={() => {
                if (suggestions.suggestionsOpen && suggestions.activeSuggestions) {
                  suggestions.setSuggestionsOpen(false);
                } else {
                  void suggestions.fetchSuggestions(false);
                }
              }}
              onRefresh={() => void suggestions.fetchSuggestions(true)}
              onLoadIntoBatch={() => void handleLoadSuggestionsIntoBatch()}
              onSelectQuestion={(q) => {
                setQuery(q);
                composerInputRef.current?.focus();
              }}
            />

            <div className="flex items-end gap-2 rounded-3xl border border-[var(--border-strong)] bg-[var(--bg-pane)] py-2 pl-4 pr-2 shadow-[var(--shadow-pane)] transition focus-within:border-[var(--accent-primary)]">
              <textarea
                ref={composerInputRef}
                rows={1}
                value={query}
                disabled={streaming || batch.isBatchBusy || cfg.readyIndexes.length === 0}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={handleKeyDown}
                placeholder={
                  batch.isBatchBusy
                    ? "Batch running — use Batch controls above to pause or stop..."
                    : cfg.readyIndexes.length > 0
                      ? `Ask ${selectedDocument.filename} (Enter to compare)...`
                      : "Index a strategy first to enable Arena queries..."
                }
                className="max-h-36 min-h-[24px] flex-1 resize-none bg-transparent py-1.5 text-sm leading-relaxed text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none disabled:opacity-50"
              />

              {!cfg.runEval && (
                <span className="mb-1.5 hidden shrink-0 whitespace-nowrap rounded-full bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-medium text-[var(--text-muted)] sm:inline-flex">
                  Judge: Off
                </span>
              )}

              {streaming ? (
                <button
                  type="button"
                  onClick={abortStream}
                  aria-label="Stop"
                  title="Stop generation"
                  className="inline-flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[var(--status-danger-soft)] text-[var(--status-danger)] transition hover:opacity-85"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!canSend || batch.isBatchBusy}
                  aria-label="Compare"
                  title="Compare (Enter)"
                  className="inline-flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:cursor-not-allowed disabled:bg-[var(--bg-hover)] disabled:text-[var(--text-muted)]"
                >
                  <ArrowUp className="h-4 w-4" strokeWidth={2.25} />
                </button>
              )}
            </div>
          </div>
        </form>
      </div>

      <ConfirmModal
        open={pendingConfirm !== null}
        title={
          pendingConfirm?.kind === "clear_history" ? "Clear Arena history?" : "Remove Arena run?"
        }
        description={
          pendingConfirm?.kind === "clear_history"
            ? `This permanently deletes all ${pendingConfirm.runCount} Arena comparison ${
                pendingConfirm.runCount === 1 ? "run" : "runs"
              } for this document. This action cannot be undone.`
            : "This permanently deletes this comparison card and its evaluation scores from Arena history."
        }
        detail={
          pendingConfirm?.kind === "clear_history"
            ? pendingConfirm.filename
            : pendingConfirm?.kind === "delete_run"
              ? pendingConfirm.queryPreview
              : undefined
        }
        confirmLabel={
          pendingConfirm?.kind === "clear_history" ? "Clear History" : "Remove Card"
        }
        confirming={history.clearingHistory || history.deletingRunId !== null}
        onCancel={() => setPendingConfirm(null)}
        onConfirm={async () => {
          if (!pendingConfirm) {
            return;
          }
          if (pendingConfirm.kind === "clear_history") {
            await history.handleClearHistory();
          } else {
            await history.handleDeleteRun(pendingConfirm.runId);
          }
          setPendingConfirm(null);
        }}
      />

      <SaveBenchmarkReportModal
        open={saveReportOpen}
        documentId={selectedDocument.id}
        documentFilename={selectedDocument.filename}
        mode={cfg.mode}
        sideALabel={cfg.sideALabel}
        sideBLabel={cfg.sideBLabel}
        modelA={cfg.modelA}
        modelB={cfg.modelB}
        judgeModel={cfg.judgeModel}
        runEval={cfg.runEval}
        authRole={authRole}
        completedItems={batch.completedBatchItems}
        onClose={() => setSaveReportOpen(false)}
        onOpenResultReport={onOpenResultReport}
      />

      {inspectedConfigRun && (
        <RunConfigModal
          run={inspectedConfigRun}
          indexes={selectedDocument.indexes}
          readyIndexes={cfg.readyIndexes}
          models={cfg.models}
          applyDisabled={streaming || batch.isBatchBusy || cfg.readyIndexes.length === 0}
          onApplyConfig={(run) => {
            cfg.applyRunConfig(run);
            setInspectedConfigRun(null);
          }}
          onClose={() => setInspectedConfigRun(null)}
        />
      )}
    </section>
  );
}
