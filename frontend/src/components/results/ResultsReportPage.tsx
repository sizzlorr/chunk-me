import { FileJson2, Loader2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiClient, type StoredAuth } from "../../api/client";
import type { ProdPublishConfigResponse } from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import { ConfirmModal } from "../ui/ConfirmModal";
import { PublishBenchmarkReportModal } from "./PublishBenchmarkReportModal";
import { PublishToProdModal } from "./PublishToProdModal";
import { ReportConclusionsCard } from "./ReportConclusionsCard";
import { ReportHeaderActions } from "./ReportHeaderActions";
import { formatPct, ReportKpiStrip } from "./ReportKpiStrip";
import {
  FailureTaxonomyChart,
  QualityCostParetoChart,
  QuerySuiteHeatmap,
  StageLatencyChart,
  SuiteLatencyChart,
  SuiteQualityChart,
  SuiteVerdictChart,
} from "./ResultsCharts";
import { SavedReportsDirectory } from "./SavedReportsDirectory";
import {
  TrialInspectorTable,
  type QueryTypeFilter,
  type SortKey,
  type WinnerFilter,
} from "./TrialInspectorTable";
import { buildCsvExport, runTotalCostUsd, summarizeRuns } from "./parseResultsJson";
import { useResultsReportLoader } from "./useResultsReportLoader";

interface ResultsReportPageProps {
  reportIdOrSlug: string | null;
  auth: StoredAuth | null;
  onNavigate: (to: string) => void;
  onOpenWorkbench: () => void;
}

export function ResultsReportPage({
  reportIdOrSlug,
  auth,
  onNavigate,
  onOpenWorkbench,
}: ResultsReportPageProps) {
  const [editingReport, setEditingReport] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [publishModalOpen, setPublishModalOpen] = useState(false);
  const [publishToProdModalOpen, setPublishToProdModalOpen] = useState(false);
  const [prodPublishConfig, setProdPublishConfig] = useState<ProdPublishConfigResponse | null>(
    null
  );

  const [activeSuiteKey, setActiveSuiteKey] = useState<string>("all");
  const [winnerFilter, setWinnerFilter] = useState<WinnerFilter>("all");
  const [queryTypeFilter, setQueryTypeFilter] = useState<QueryTypeFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState<SortKey>("default");
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);

  const resetTableControls = useCallback(() => {
    setActiveSuiteKey("all");
    setWinnerFilter("all");
    setQueryTypeFilter("all");
    setSearchQuery("");
    setExpandedRunId(null);
  }, []);

  const closeEditor = useCallback(() => setEditingReport(false), []);
  const closeDeleteModal = useCallback(() => setConfirmDeleteOpen(false), []);

  const isAdmin = auth?.role === "admin";
  const isLocalDevHost =
    Boolean((import.meta as ImportMeta & { env?: { DEV?: boolean } }).env?.DEV) ||
    window.location.hostname === "localhost" ||
    window.location.hostname === "127.0.0.1";

  useEffect(() => {
    if (!isAdmin || !isLocalDevHost) {
      setProdPublishConfig(null);
      return;
    }
    let cancelled = false;
    void apiClient
      .getProdPublishConfig()
      .then((config) => {
        if (!cancelled) {
          setProdPublishConfig(config);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setProdPublishConfig(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isAdmin, isLocalDevHost]);

  const loader = useResultsReportLoader({
    reportIdOrSlug,
    isAdmin,
    onNavigate,
    onResetView: resetTableControls,
    onCloseEditor: closeEditor,
    onCloseDeleteModal: closeDeleteModal,
  });

  const { dataset, reportDetail, sideALabel, sideBLabel } = loader;

  const suiteScopedRuns = useMemo(() => {
    if (!dataset) {
      return [];
    }
    if (activeSuiteKey === "all") {
      return dataset.runs;
    }
    return dataset.runs.filter((run) => run.suiteKey === activeSuiteKey);
  }, [activeSuiteKey, dataset]);

  const overallSummary = useMemo(() => {
    if (suiteScopedRuns.length === 0) {
      return null;
    }
    return summarizeRuns(
      suiteScopedRuns,
      activeSuiteKey,
      activeSuiteKey === "all" ? "All Suites" : suiteScopedRuns[0].suiteLabel
    );
  }, [activeSuiteKey, suiteScopedRuns]);

  const filteredRuns = useMemo(() => {
    const qLower = searchQuery.trim().toLowerCase();
    const list = suiteScopedRuns.filter((run) => {
      if (winnerFilter !== "all" && run.winner !== winnerFilter) {
        return false;
      }
      if (queryTypeFilter === "answerable" && run.isAbstentionProbe) {
        return false;
      }
      if (queryTypeFilter === "abstention" && !run.isAbstentionProbe) {
        return false;
      }
      if (!qLower) {
        return true;
      }
      return (
        run.query.toLowerCase().includes(qLower) ||
        run.reasoning.toLowerCase().includes(qLower) ||
        run.responseA.toLowerCase().includes(qLower) ||
        run.responseB.toLowerCase().includes(qLower)
      );
    });

    if (sortBy === "relevancy_gap") {
      return [...list].sort((a, b) => {
        const gapA = Math.abs((a.evalA?.answerRelevancy ?? 0) - (a.evalB?.answerRelevancy ?? 0));
        const gapB = Math.abs((b.evalA?.answerRelevancy ?? 0) - (b.evalB?.answerRelevancy ?? 0));
        return gapB - gapA;
      });
    }
    if (sortBy === "latency") {
      return [...list].sort(
        (a, b) =>
          Math.max(b.metricsB.totalMs, b.metricsA.totalMs) -
          Math.max(a.metricsB.totalMs, a.metricsA.totalMs)
      );
    }
    if (sortBy === "cost") {
      return [...list].sort((a, b) => runTotalCostUsd(b) - runTotalCostUsd(a));
    }
    return list;
  }, [queryTypeFilter, searchQuery, sortBy, suiteScopedRuns, winnerFilter]);

  function handleSelectRunFromMatrix(runId: string) {
    setWinnerFilter("all");
    setQueryTypeFilter("all");
    setSearchQuery("");
    setExpandedRunId(runId);
    window.requestAnimationFrame(() => {
      const el = document.querySelector(`[data-result-run-id="${CSS.escape(runId)}"]`);
      if (el instanceof HTMLElement) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });
  }

  function handleExportCsv() {
    if (filteredRuns.length === 0) {
      return;
    }
    const csv = buildCsvExport(filteredRuns, sideALabel, sideBLabel);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "chunkme-benchmark-results.csv";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  const canManageReport = Boolean(reportDetail && (reportDetail.is_owner || isAdmin));
  const activeTaxonomy = reportDetail?.failure_taxonomy ?? dataset?.failureTaxonomy ?? null;

  return (
    <div
      onDragEnter={loader.handleDragEnter}
      onDragOver={loader.handleDragOver}
      onDragLeave={loader.handleDragLeave}
      onDrop={loader.handleDrop}
      className="relative min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]"
    >
      <input
        ref={loader.fileInputRef}
        type="file"
        accept=".json,application/json"
        onChange={loader.handleFileInputChange}
        className="hidden"
      />

      {loader.draggingJson && (
        <div className="pointer-events-none fixed inset-4 z-50 flex flex-col items-center justify-center gap-2 rounded-[24px] border-2 border-dashed border-[var(--accent-primary)] bg-[var(--bg-canvas)]/90 backdrop-blur-sm">
          <FileJson2 className="h-10 w-10 text-[var(--accent-primary)]" />
          <p className="text-base font-semibold text-[var(--text-primary)]">
            Drop Benchmark Report, Langfuse, or Batch Scorecard JSON to visualize
          </p>
          <p className="text-xs text-[var(--text-muted)]">
            Processed 100% client-side in your browser
          </p>
        </div>
      )}

      <ReportHeaderActions
        reportIdOrSlug={reportIdOrSlug}
        reportDetail={reportDetail}
        dataset={dataset}
        isAdmin={isAdmin}
        canManageReport={canManageReport}
        isCustomDataset={loader.isCustomDataset}
        editingReport={editingReport}
        publishingExisting={loader.publishingExisting}
        canExportCsv={filteredRuns.length > 0}
        onOpenWorkbench={onOpenWorkbench}
        onNavigate={onNavigate}
        onQuickPublish={() => void loader.handleQuickPublishReport()}
        onOpenPublishToProd={() => setPublishToProdModalOpen(true)}
        prodPublishTargetUrl={
          prodPublishConfig?.enabled ? prodPublishConfig.target_base_url : null
        }
        onToggleEdit={() => setEditingReport((prev) => !prev)}
        onOpenDeleteConfirm={() => setConfirmDeleteOpen(true)}
        onOpenPublishModal={() => setPublishModalOpen(true)}
        onTriggerUpload={() => loader.fileInputRef.current?.click()}
        onResetDefault={() => void loader.loadDirectoryView()}
        onExportCsv={handleExportCsv}
      />

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6">
        {loader.error && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-4 py-3 text-sm text-[var(--status-danger)]"
          >
            <span className="min-w-0 [overflow-wrap:anywhere]">{loader.error}</span>
            {reportIdOrSlug && (
              <button
                type="button"
                onClick={() => onNavigate("/results")}
                className="cursor-pointer rounded-full border border-[var(--border-strong)] bg-[var(--bg-pane)] px-3 py-1 text-xs font-medium text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
              >
                Back to Results Directory
              </button>
            )}
          </div>
        )}

        {!reportIdOrSlug && (
          <SavedReportsDirectory
            reports={loader.savedReports}
            isAdmin={isAdmin}
            loadError={loader.savedReportsError}
            canPublish={dataset !== null}
            onSelectReport={(target) => onNavigate(`/results/${encodeURIComponent(target)}`)}
            onPublishClick={() => setPublishModalOpen(true)}
            onRetry={() => void loader.loadDirectoryView()}
          />
        )}

        {reportDetail && (
          <ReportConclusionsCard
            report={reportDetail}
            editing={editingReport}
            userRole={auth?.role ?? null}
            onCancelEdit={() => setEditingReport(false)}
            onUpdated={loader.handleReportUpdated}
          />
        )}

        {loader.loading && !dataset ? (
          <div className="flex items-center justify-center gap-2 py-24 text-sm text-[var(--text-muted)]">
            <Loader2 className="h-5 w-5 animate-spin text-[var(--accent-primary)]" />
            <span>Parsing benchmark results...</span>
          </div>
        ) : dataset && overallSummary ? (
          <>
            <section className="flex flex-wrap items-center justify-between gap-3 rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-3.5 [box-shadow:var(--shadow-pane)]">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-[13px] font-medium text-[var(--text-secondary)]">
                  Suites:
                </span>
                <button
                  type="button"
                  onClick={() => setActiveSuiteKey("all")}
                  className={`cursor-pointer rounded-full border px-3 py-1 font-medium transition ${
                    activeSuiteKey === "all"
                      ? "border-[var(--side-a)] bg-[var(--side-a-soft)] text-[var(--side-a)]"
                      : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  All Suites ({dataset.runs.length})
                </button>
                {dataset.suites.map((suite) => (
                  <button
                    key={suite.suiteKey}
                    type="button"
                    onClick={() => setActiveSuiteKey(suite.suiteKey)}
                    className={`cursor-pointer rounded-full border px-3 py-1 font-medium transition ${
                      activeSuiteKey === suite.suiteKey
                        ? "border-[var(--side-b)] bg-[var(--side-b-soft)] text-[var(--side-b)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {suite.suiteLabel} ({suite.runsCount})
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                <label className="inline-flex items-center gap-1.5">
                  <span className="rounded-full bg-[var(--side-a-soft)] px-2 py-0.5 font-mono text-[10px] font-semibold text-[var(--side-a)]">
                    Side A
                  </span>
                  <input
                    type="text"
                    value={sideALabel}
                    onChange={(event) => loader.setSideALabel(event.target.value)}
                    aria-label="Side A display label"
                    className="h-7 w-44 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 text-xs text-[var(--text-primary)] focus:border-[var(--side-a)] focus:outline-none"
                  />
                </label>
                <label className="inline-flex items-center gap-1.5">
                  <span className="rounded-full bg-[var(--side-b-soft)] px-2 py-0.5 font-mono text-[10px] font-semibold text-[var(--side-b)]">
                    Side B
                  </span>
                  <input
                    type="text"
                    value={sideBLabel}
                    onChange={(event) => loader.setSideBLabel(event.target.value)}
                    aria-label="Side B display label"
                    className="h-7 w-44 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 text-xs text-[var(--text-primary)] focus:border-[var(--side-b)] focus:outline-none"
                  />
                </label>
              </div>
            </section>

            <ReportKpiStrip
              overallSummary={overallSummary}
              activeSuiteKey={activeSuiteKey}
              suitesCount={dataset.suites.length}
              distinctQueriesCount={dataset.distinctQueries.length}
            />

            <section className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <SuiteQualityChart
                suites={dataset.suites}
                sideALabel={sideALabel}
                sideBLabel={sideBLabel}
              />
              <SuiteVerdictChart
                suites={dataset.suites}
                sideALabel={sideALabel}
                sideBLabel={sideBLabel}
              />
              <SuiteLatencyChart
                suites={dataset.suites}
                sideALabel={sideALabel}
                sideBLabel={sideBLabel}
              />
              <QuerySuiteHeatmap
                queries={dataset.distinctQueries}
                suites={dataset.suites}
                runs={dataset.runs}
                selectedRunId={expandedRunId}
                onSelectRun={handleSelectRunFromMatrix}
              />
              <StageLatencyChart
                suites={dataset.suites}
                sideALabel={sideALabel}
                sideBLabel={sideBLabel}
              />
              <QualityCostParetoChart
                suites={dataset.suites}
                sideALabel={sideALabel}
                sideBLabel={sideBLabel}
              />
              {activeTaxonomy && (
                <FailureTaxonomyChart
                  taxonomy={activeTaxonomy}
                  sideALabel={sideALabel}
                  sideBLabel={sideBLabel}
                />
              )}
            </section>

            <section className="overflow-hidden rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] [box-shadow:var(--shadow-pane)]">
              <div className="border-b border-[var(--border-subtle)] px-4 py-3">
                <h2 className="text-[13px] font-medium text-[var(--text-secondary)]">
                  Suite comparison summary
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[11px] font-medium text-[var(--text-muted)]">
                    <tr>
                      <th className="px-4 py-2.5">Retrieval suite</th>
                      <th className="px-3 py-2.5 text-center">Runs</th>
                      <th className="px-3 py-2.5 text-center">A / Tie / B</th>
                      <th className="px-3 py-2.5 text-right">Faith (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Rel (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Cit (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Avg TTFT (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Avg Total (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Avg In Tok</th>
                      <th className="px-4 py-2.5 text-right">Gen cost</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border-subtle)]">
                    {dataset.suites.map((suite) => (
                      <tr
                        key={suite.suiteKey}
                        onClick={() =>
                          setActiveSuiteKey((prev) =>
                            prev === suite.suiteKey ? "all" : suite.suiteKey
                          )
                        }
                        className={`cursor-pointer transition hover:bg-[var(--bg-hover)] ${
                          activeSuiteKey === suite.suiteKey ? "bg-[var(--side-b-soft)]" : ""
                        }`}
                      >
                        <td className="whitespace-nowrap px-4 py-2.5 font-medium text-[var(--text-primary)]">
                          {suite.suiteLabel}
                        </td>
                        <td className="px-3 py-2.5 text-center font-mono text-[var(--text-secondary)]">
                          {suite.runsCount}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-center font-mono">
                          <span className="text-[var(--side-a)]">{suite.winsA}</span>
                          <span className="text-[var(--text-muted)]"> / </span>
                          <span className="text-[var(--text-secondary)]">{suite.ties}</span>
                          <span className="text-[var(--text-muted)]"> / </span>
                          <span className="text-[var(--side-b)]">{suite.winsB}</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                          <span className="text-[var(--side-a)]">{formatPct(suite.avgFaithA)}</span>
                          <span className="text-[var(--text-muted)]"> / </span>
                          <span className="text-[var(--side-b)]">{formatPct(suite.avgFaithB)}</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                          <span className="text-[var(--side-a)]">{formatPct(suite.avgRelA)}</span>
                          <span className="text-[var(--text-muted)]"> / </span>
                          <span className="text-[var(--side-b)]">{formatPct(suite.avgRelB)}</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                          <span className="text-[var(--side-a)]">{formatPct(suite.avgCitA)}</span>
                          <span className="text-[var(--text-muted)]"> / </span>
                          <span className="text-[var(--side-b)]">{formatPct(suite.avgCitB)}</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[var(--text-secondary)]">
                          {suite.avgTtftA ? formatDurationMs(suite.avgTtftA) : "—"} /{" "}
                          {suite.avgTtftB ? formatDurationMs(suite.avgTtftB) : "—"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[var(--text-secondary)]">
                          {formatDurationMs(suite.avgTotalMsA)} /{" "}
                          {formatDurationMs(suite.avgTotalMsB)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[var(--text-muted)]">
                          {Math.round(suite.avgInputTokensA)} / {Math.round(suite.avgInputTokensB)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-right font-mono text-[var(--status-success)]">
                          ${suite.totalCostUsd.toFixed(5)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <TrialInspectorTable
              runs={filteredRuns}
              sideALabel={sideALabel}
              sideBLabel={sideBLabel}
              abstentionCount={overallSummary.abstentionCount}
              expandedRunId={expandedRunId}
              onToggleExpand={(runId) =>
                setExpandedRunId((prev) => (prev === runId ? null : runId))
              }
              searchQuery={searchQuery}
              onSearchQueryChange={setSearchQuery}
              winnerFilter={winnerFilter}
              onWinnerFilterChange={setWinnerFilter}
              queryTypeFilter={queryTypeFilter}
              onQueryTypeFilterChange={setQueryTypeFilter}
              sortBy={sortBy}
              onSortByChange={setSortBy}
              onResetFilters={resetTableControls}
            />
          </>
        ) : null}
      </main>

      {!reportIdOrSlug && dataset !== null && (
        <PublishBenchmarkReportModal
          open={publishModalOpen}
          dataset={dataset}
          sideALabel={sideALabel}
          sideBLabel={sideBLabel}
          onClose={() => setPublishModalOpen(false)}
          onPublished={loader.handleReportPublished}
          onOpenReport={(target) => onNavigate(`/results/${encodeURIComponent(target)}`)}
        />
      )}

      {reportDetail && prodPublishConfig?.enabled && prodPublishConfig.target_base_url && (
        <PublishToProdModal
          open={publishToProdModalOpen}
          report={reportDetail}
          targetBaseUrl={prodPublishConfig.target_base_url}
          hasDefaultPasscode={prodPublishConfig.has_default_passcode}
          onClose={() => setPublishToProdModalOpen(false)}
        />
      )}

      <ConfirmModal
        open={confirmDeleteOpen}
        title="Delete benchmark report?"
        description={`Permanently delete "${reportDetail?.title ?? "this benchmark report"}"? Source Arena runs are unaffected, but this report URL will stop working.`}
        confirmLabel={loader.deletingReport ? "Deleting..." : "Delete Report"}
        onCancel={() => {
          if (!loader.deletingReport) {
            setConfirmDeleteOpen(false);
          }
        }}
        onConfirm={() => void loader.handleConfirmDeleteReport()}
      />
    </div>
  );
}
