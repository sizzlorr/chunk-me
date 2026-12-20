import {
  ArrowLeft,
  Award,
  BarChart3,
  Check,
  Download,
  FileJson2,
  FolderOpen,
  Globe,
  Link2,
  Loader2,
  Lock,
  Pencil,
  RotateCcw,
  Scale,
  Timer,
  Trash2,
  Upload,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from "react";
import { apiClient, type StoredAuth } from "../../api/client";
import type { BenchmarkReportDetail, BenchmarkReportSummary } from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import { ConfirmModal } from "../ui/ConfirmModal";
import { copyText } from "../ui/CopyButton";
import { ReportConclusionsCard } from "./ReportConclusionsCard";
import { PublishBenchmarkReportModal } from "./PublishBenchmarkReportModal";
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
import {
  buildCsvExport,
  parseResultsPayload,
  runTotalCostUsd,
  summarizeRuns,
  type ParsedResultsDataset,
} from "./parseResultsJson";

const MAX_RESULTS_JSON_BYTES = 10 * 1024 * 1024;

interface ResultsReportPageProps {
  reportIdOrSlug: string | null;
  auth: StoredAuth | null;
  onNavigate: (to: string) => void;
  onOpenWorkbench: () => void;
}

function pct(value: number | null): string {
  return value === null ? "—" : `${(value * 100).toFixed(1)}%`;
}

export function ResultsReportPage({
  reportIdOrSlug,
  auth,
  onNavigate,
  onOpenWorkbench,
}: ResultsReportPageProps) {
  const [dataset, setDataset] = useState<ParsedResultsDataset | null>(null);
  const [reportDetail, setReportDetail] = useState<BenchmarkReportDetail | null>(null);
  const [savedReports, setSavedReports] = useState<BenchmarkReportSummary[]>([]);
  const [savedReportsError, setSavedReportsError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isCustomDataset, setIsCustomDataset] = useState(false);
  const [draggingJson, setDraggingJson] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [editingReport, setEditingReport] = useState(false);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deletingReport, setDeletingReport] = useState(false);
  const [publishModalOpen, setPublishModalOpen] = useState(false);
  const [publishingExisting, setPublishingExisting] = useState(false);

  const [sideALabel, setSideALabel] = useState("Recursive (fixed-window)");
  const [sideBLabel, setSideBLabel] = useState("Markdown Header");
  const [activeSuiteKey, setActiveSuiteKey] = useState<string>("all");
  const [winnerFilter, setWinnerFilter] = useState<WinnerFilter>("all");
  const [queryTypeFilter, setQueryTypeFilter] = useState<QueryTypeFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState<SortKey>("default");
  const [expandedRunId, setExpandedRunId] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef(0);

  const resetTableControls = useCallback(() => {
    setActiveSuiteKey("all");
    setWinnerFilter("all");
    setQueryTypeFilter("all");
    setSearchQuery("");
    setExpandedRunId(null);
  }, []);

  const loadDirectoryView = useCallback(async () => {
    setLoading(true);
    setError(null);
    setReportDetail(null);
    setEditingReport(false);
    const [showcaseResult, savedResult] = await Promise.allSettled([
      fetch("/data/results.json").then(async (response) => {
        if (!response.ok) {
          throw new Error(`HTTP ${response.status} loading default benchmark results.`);
        }
        return (await response.json()) as unknown;
      }),
      apiClient.listResults(50),
    ]);

    if (savedResult.status === "fulfilled") {
      setSavedReports(savedResult.value);
      setSavedReportsError(null);
    } else {
      const reason = savedResult.reason;
      setSavedReports([]);
      setSavedReportsError(
        reason instanceof Error ? reason.message : "Failed to load saved benchmark reports."
      );
    }

    if (showcaseResult.status === "fulfilled") {
      try {
        const parsed = parseResultsPayload(showcaseResult.value, "data-tests/results.json");
        setDataset(parsed);
        setSideALabel(parsed.defaultSideALabel);
        setSideBLabel(parsed.defaultSideBLabel);
        resetTableControls();
        setIsCustomDataset(false);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to parse benchmark results.");
      }
    } else {
      const reason = showcaseResult.reason;
      setError(reason instanceof Error ? reason.message : "Failed to load benchmark results.");
    }
    setLoading(false);
  }, [resetTableControls]);

  const loadReportDetail = useCallback(
    async (idOrSlug: string) => {
      setLoading(true);
      setError(null);
      setDataset(null);
      setReportDetail(null);
      setEditingReport(false);
      try {
        const detail = await apiClient.getResult(idOrSlug);
        const parsed = parseResultsPayload(
          detail.payload,
          detail.slug ? `/results/${detail.slug}` : detail.document_filename
        );
        setReportDetail(detail);
        setDataset(parsed);
        setSideALabel(parsed.defaultSideALabel);
        setSideBLabel(parsed.defaultSideBLabel);
        resetTableControls();
        setIsCustomDataset(false);
        document.title = `${detail.title} — ChunkMe`;
      } catch (err) {
        setError(err instanceof Error ? err.message : "Benchmark report could not be loaded.");
      } finally {
        setLoading(false);
      }
    },
    [resetTableControls]
  );

  useEffect(() => {
    if (reportIdOrSlug) {
      void loadReportDetail(reportIdOrSlug);
    } else {
      void loadDirectoryView();
    }
  }, [loadDirectoryView, loadReportDetail, reportIdOrSlug]);

  async function loadJsonFile(file: File) {
    setError(null);
    if (file.size > MAX_RESULTS_JSON_BYTES) {
      setError("JSON file exceeds the 10 MB client-side limit. Please upload a smaller export.");
      return;
    }
    try {
      const text = await file.text();
      const raw: unknown = JSON.parse(text);
      const parsed = parseResultsPayload(raw, file.name);
      setReportDetail(null);
      setDataset(parsed);
      setSideALabel(parsed.defaultSideALabel);
      setSideBLabel(parsed.defaultSideBLabel);
      resetTableControls();
      setIsCustomDataset(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not parse uploaded JSON file.");
    }
  }

  function handleFileInputChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) {
      void loadJsonFile(file);
    }
  }

  function handleDragEnter(event: DragEvent<HTMLDivElement>) {
    if (reportIdOrSlug !== null || !Array.from(event.dataTransfer.types).includes("Files")) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current += 1;
    setDraggingJson(true);
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    if (reportIdOrSlug === null && Array.from(event.dataTransfer.types).includes("Files")) {
      event.preventDefault();
    }
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    if (reportIdOrSlug !== null || !Array.from(event.dataTransfer.types).includes("Files")) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setDraggingJson(false);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    if (reportIdOrSlug !== null || !Array.from(event.dataTransfer.types).includes("Files")) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current = 0;
    setDraggingJson(false);
    const file = event.dataTransfer.files?.[0];
    if (file) {
      void loadJsonFile(file);
    }
  }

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
      const el = document.querySelector(`[data-result-run-id="${runId}"]`);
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

  async function handleCopyShareLink() {
    const ok = await copyText(window.location.href);
    if (ok) {
      setCopiedLink(true);
      window.setTimeout(() => setCopiedLink(false), 1500);
    }
  }

  async function handleConfirmDeleteReport() {
    if (!reportDetail) {
      return;
    }
    setDeletingReport(true);
    try {
      await apiClient.deleteResult(reportDetail.slug ?? reportDetail.id);
      setConfirmDeleteOpen(false);
      onNavigate("/results");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete benchmark report.");
      setConfirmDeleteOpen(false);
    } finally {
      setDeletingReport(false);
    }
  }

  async function handleQuickPublishReport() {
    if (!reportDetail || reportDetail.is_public || !isAdmin) {
      return;
    }
    setPublishingExisting(true);
    setError(null);
    try {
      const updated = await apiClient.updateResult(reportDetail.slug ?? reportDetail.id, {
        is_public: true,
      });
      setReportDetail(updated);
      document.title = `${updated.title} — ChunkMe`;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to publish benchmark report.");
    } finally {
      setPublishingExisting(false);
    }
  }

  const isAdmin = auth?.role === "admin";
  const canManageReport = Boolean(reportDetail && (reportDetail.is_owner || isAdmin));
  const activeTaxonomy = reportDetail?.failure_taxonomy ?? dataset?.failureTaxonomy ?? null;

  return (
    <div
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className="relative min-h-screen bg-slate-950 text-slate-100"
    >
      <input
        ref={fileInputRef}
        type="file"
        accept=".json,application/json"
        onChange={handleFileInputChange}
        className="hidden"
      />

      {draggingJson && (
        <div className="pointer-events-none fixed inset-4 z-50 flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-cyan-400 bg-slate-950/85 backdrop-blur-sm">
          <FileJson2 className="h-10 w-10 text-cyan-400" />
          <p className="text-base font-semibold text-cyan-100">
            Drop Benchmark Report, Langfuse, or Batch Scorecard JSON to visualize
          </p>
          <p className="text-xs text-slate-400">
            Processed 100% client-side in your browser
          </p>
        </div>
      )}

      {/* Sticky Top Header */}
      <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={onOpenWorkbench}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-cyan-500/45 hover:text-cyan-200"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span>Workbench</span>
            </button>

            {reportIdOrSlug !== null && (
              <button
                type="button"
                onClick={() => onNavigate("/results")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-indigo-500/45 hover:text-indigo-200"
              >
                <FolderOpen className="h-3.5 w-3.5" />
                <span>All Results</span>
              </button>
            )}

            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-indigo-500/35 bg-indigo-500/15 text-indigo-300">
                <BarChart3 className="h-4 w-4" />
              </span>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="text-sm font-bold tracking-tight text-slate-100 sm:text-base">
                    {reportDetail
                      ? reportDetail.title
                      : reportIdOrSlug !== null
                        ? "Benchmark Report"
                        : "ChunkMe Experiment Results"}
                  </h1>
                  {reportDetail && (
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                        reportDetail.is_public
                          ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                          : "border-slate-700 bg-slate-900 text-slate-300"
                      }`}
                    >
                      {reportDetail.is_public ? (
                        <Globe className="h-2.5 w-2.5" />
                      ) : (
                        <Lock className="h-2.5 w-2.5" />
                      )}
                      <span>{reportDetail.is_public ? "Public" : "Private"}</span>
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-slate-400">
                  {reportDetail ? (
                    <>
                      Doc:{" "}
                      <span className="font-mono text-slate-300">
                        {reportDetail.document_filename}
                      </span>
                    </>
                  ) : reportIdOrSlug !== null ? (
                    <>
                      Report:{" "}
                      <span className="font-mono text-slate-300">{reportIdOrSlug}</span>
                    </>
                  ) : (
                    <>
                      Source:{" "}
                      <span className="font-mono text-slate-300">
                        {dataset?.sourceLabel ?? "data-tests/results.json"}
                      </span>
                    </>
                  )}
                  {dataset?.modelsUsed.length ? (
                    <>
                      {" · Model: "}
                      <span className="font-mono text-cyan-300">
                        {dataset.modelsUsed.join(", ")}
                      </span>
                    </>
                  ) : null}
                  {dataset?.judgeModels.length ? (
                    <>
                      {" · Judge: "}
                      <span className="font-mono text-indigo-300">
                        {dataset.judgeModels.join(", ")}
                      </span>
                    </>
                  ) : null}
                </p>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            {reportDetail && (
              <button
                type="button"
                onClick={() => void handleCopyShareLink()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 transition hover:border-cyan-500/45 hover:text-cyan-200"
              >
                {copiedLink ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-400" />
                    <span className="text-emerald-300">Copied Link</span>
                  </>
                ) : (
                  <>
                    <Link2 className="h-3.5 w-3.5 text-cyan-400" />
                    <span>Copy Link</span>
                  </>
                )}
              </button>
            )}
            {canManageReport && (
              <>
                {isAdmin && reportDetail && !reportDetail.is_public && (
                  <button
                    type="button"
                    disabled={publishingExisting}
                    onClick={() => void handleQuickPublishReport()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 font-semibold text-emerald-200 transition hover:bg-emerald-500/25 disabled:opacity-45"
                  >
                    {publishingExisting ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Globe className="h-3.5 w-3.5" />
                    )}
                    <span>{publishingExisting ? "Publishing..." : "Publish"}</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setEditingReport((prev) => !prev)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 transition hover:border-indigo-500/50 hover:text-indigo-200"
                >
                  <Pencil className="h-3.5 w-3.5 text-indigo-400" />
                  <span>{editingReport ? "Close Editor" : "Edit Report"}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDeleteOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/35 bg-rose-500/10 px-3 py-1.5 font-medium text-rose-200 transition hover:bg-rose-500/20"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  <span>Delete</span>
                </button>
              </>
            )}
            {!reportIdOrSlug && (
              <>
                {isAdmin && dataset && (
                  <button
                    type="button"
                    onClick={() => setPublishModalOpen(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 font-semibold text-emerald-200 transition hover:bg-emerald-500/25"
                  >
                    <Globe className="h-3.5 w-3.5" />
                    <span>Publish Report</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 transition hover:border-indigo-500/50 hover:text-indigo-200"
                >
                  <Upload className="h-3.5 w-3.5 text-indigo-400" />
                  <span>Load JSON</span>
                </button>
                {isCustomDataset && (
                  <button
                    type="button"
                    onClick={() => void loadDirectoryView()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 font-medium text-slate-300 transition hover:border-slate-700 hover:text-white"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    <span>Reset Default</span>
                  </button>
                )}
              </>
            )}
            <button
              type="button"
              disabled={filteredRuns.length === 0}
              onClick={handleExportCsv}
              className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 font-semibold text-cyan-200 transition hover:bg-cyan-500/25 disabled:opacity-45"
            >
              <Download className="h-3.5 w-3.5" />
              <span>Export CSV</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6">
        {error && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/35 px-4 py-3 text-sm text-rose-200"
          >
            <span>{error}</span>
            {reportIdOrSlug && (
              <button
                type="button"
                onClick={() => onNavigate("/results")}
                className="rounded-lg border border-rose-400/40 bg-rose-900/40 px-3 py-1 text-xs font-medium text-rose-100 hover:bg-rose-900/60"
              >
                Back to Results Directory
              </button>
            )}
          </div>
        )}

        {!reportIdOrSlug && (
          <SavedReportsDirectory
            reports={savedReports}
            isAdmin={isAdmin}
            loadError={savedReportsError}
            canPublish={dataset !== null}
            onSelectReport={(target) => onNavigate(`/results/${encodeURIComponent(target)}`)}
            onPublishClick={() => setPublishModalOpen(true)}
            onRetry={() => void loadDirectoryView()}
          />
        )}

        {reportDetail && (
          <ReportConclusionsCard
            report={reportDetail}
            editing={editingReport}
            userRole={auth?.role ?? null}
            onCancelEdit={() => setEditingReport(false)}
            onUpdated={(updated) => {
              setReportDetail(updated);
              setEditingReport(false);
              document.title = `${updated.title} — ChunkMe`;
            }}
          />
        )}

        {loading && !dataset ? (
          <div className="flex items-center justify-center gap-2 py-24 text-sm text-slate-400">
            <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
            <span>Parsing benchmark results...</span>
          </div>
        ) : dataset && overallSummary ? (
          <>
            {/* Strategy Names + Suite Filter Bar */}
            <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800/90 bg-slate-900/45 p-3.5">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-semibold uppercase tracking-wider text-slate-400">
                  Suites:
                </span>
                <button
                  type="button"
                  onClick={() => setActiveSuiteKey("all")}
                  className={`rounded-lg border px-2.5 py-1 font-medium transition ${
                    activeSuiteKey === "all"
                      ? "border-cyan-500/50 bg-cyan-500/20 text-cyan-200"
                      : "border-slate-800 bg-slate-950 text-slate-300 hover:border-slate-700"
                  }`}
                >
                  All Suites ({dataset.runs.length})
                </button>
                {dataset.suites.map((suite) => (
                  <button
                    key={suite.suiteKey}
                    type="button"
                    onClick={() => setActiveSuiteKey(suite.suiteKey)}
                    className={`rounded-lg border px-2.5 py-1 font-medium transition ${
                      activeSuiteKey === suite.suiteKey
                        ? "border-indigo-500/50 bg-indigo-500/20 text-indigo-200"
                        : "border-slate-800 bg-slate-950 text-slate-300 hover:border-slate-700"
                    }`}
                  >
                    {suite.suiteLabel} ({suite.runsCount})
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                <label className="inline-flex items-center gap-1.5">
                  <span className="rounded border border-cyan-500/35 bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-200">
                    Side A
                  </span>
                  <input
                    type="text"
                    value={sideALabel}
                    onChange={(event) => setSideALabel(event.target.value)}
                    aria-label="Side A display label"
                    className="h-7 w-44 rounded-lg border border-slate-800 bg-slate-950 px-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                  />
                </label>
                <label className="inline-flex items-center gap-1.5">
                  <span className="rounded border border-indigo-500/35 bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-200">
                    Side B
                  </span>
                  <input
                    type="text"
                    value={sideBLabel}
                    onChange={(event) => setSideBLabel(event.target.value)}
                    aria-label="Side B display label"
                    className="h-7 w-44 rounded-lg border border-slate-800 bg-slate-950 px-2 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
                  />
                </label>
              </div>
            </section>

            {/* KPI Summary Cards */}
            <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Evaluated Runs
                </div>
                <div className="mt-1 font-mono text-2xl font-bold text-slate-100">
                  {overallSummary.runsCount}
                </div>
                <div className="mt-1 text-[11px] text-slate-400">
                  {activeSuiteKey === "all"
                    ? `${dataset.suites.length} suites · ${dataset.distinctQueries.length} queries`
                    : overallSummary.suiteLabel}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
                <div className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  <Award className="h-3.5 w-3.5 text-indigo-400" />
                  <span>
                    {overallSummary.abstentionCount > 0 ? "Answerable Split" : "Verdict Split"}
                  </span>
                </div>
                <div className="mt-1.5 flex items-baseline gap-1.5 font-mono text-sm font-bold">
                  <span className="text-cyan-300">{overallSummary.winsA}A</span>
                  <span className="text-slate-600">/</span>
                  <span className="text-slate-300">{overallSummary.ties}T</span>
                  <span className="text-slate-600">/</span>
                  <span className="text-indigo-300">{overallSummary.winsB}B</span>
                </div>
                <div className="mt-2 flex h-2 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    style={{
                      width: `${(overallSummary.winsA / Math.max(1, overallSummary.answerableCount)) * 100}%`,
                    }}
                    className="bg-cyan-400"
                  />
                  <div
                    style={{
                      width: `${(overallSummary.ties / Math.max(1, overallSummary.answerableCount)) * 100}%`,
                    }}
                    className="bg-slate-600"
                  />
                  <div
                    style={{
                      width: `${(overallSummary.winsB / Math.max(1, overallSummary.answerableCount)) * 100}%`,
                    }}
                    className="bg-indigo-400"
                  />
                </div>
                {overallSummary.abstentionCount > 0 && (
                  <div className="mt-1.5 font-mono text-[11px] text-amber-300">
                    Abstention Pass: A {overallSummary.abstentionPassA}/
                    {overallSummary.abstentionCount} · B {overallSummary.abstentionPassB}/
                    {overallSummary.abstentionCount}
                  </div>
                )}
              </div>

              <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
                <div className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  <Scale className="h-3.5 w-3.5 text-cyan-400" />
                  <span>
                    {overallSummary.abstentionCount > 0
                      ? "Answerable Relevancy"
                      : "Mean Relevancy"}
                  </span>
                </div>
                <div className="mt-1 flex items-baseline gap-2 font-mono text-lg font-bold">
                  <span className="text-cyan-300">{pct(overallSummary.avgRelA)}</span>
                  <span className="text-xs font-normal text-slate-500">vs</span>
                  <span className="text-indigo-300">{pct(overallSummary.avgRelB)}</span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-400">
                  Faith: {pct(overallSummary.avgFaithA)} / {pct(overallSummary.avgFaithB)}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
                <div className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  <Timer className="h-3.5 w-3.5 text-emerald-400" />
                  <span>Avg TTFT (A / B)</span>
                </div>
                <div className="mt-1 flex items-baseline gap-1.5 font-mono text-lg font-bold">
                  <span className="text-cyan-300">
                    {overallSummary.avgTtftA ? formatDurationMs(overallSummary.avgTtftA) : "—"}
                  </span>
                  <span className="text-xs font-normal text-slate-500">/</span>
                  <span className="text-indigo-300">
                    {overallSummary.avgTtftB ? formatDurationMs(overallSummary.avgTtftB) : "—"}
                  </span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-400">
                  Total: {formatDurationMs(overallSummary.avgTotalMsA)} /{" "}
                  {formatDurationMs(overallSummary.avgTotalMsB)}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Generation Spend
                </div>
                <div className="mt-1 font-mono text-2xl font-bold text-emerald-300">
                  ${overallSummary.totalCostUsd.toFixed(4)}
                </div>
                <div className="mt-1 font-mono text-[11px] text-slate-400">
                  Avg In: {Math.round(overallSummary.avgInputTokensA)}t /{" "}
                  {Math.round(overallSummary.avgInputTokensB)}t
                </div>
              </div>
            </section>

            {/* Interactive Charts Grid */}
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

            {/* Suite Comparison Summary Table */}
            <section className="overflow-hidden rounded-2xl border border-slate-800/90 bg-slate-900/55">
              <div className="border-b border-slate-800 px-4 py-3">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                  Suite Comparison Summary Table
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800/90 bg-slate-950/60 text-[11px] uppercase text-slate-400">
                    <tr>
                      <th className="px-4 py-2.5">Retrieval Suite</th>
                      <th className="px-3 py-2.5 text-center">Runs</th>
                      <th className="px-3 py-2.5 text-center">A / Tie / B</th>
                      <th className="px-3 py-2.5 text-right">Faith (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Rel (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Cit (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Avg TTFT (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Avg Total (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Avg In Tok</th>
                      <th className="px-4 py-2.5 text-right">Gen Cost</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {dataset.suites.map((suite) => (
                      <tr
                        key={suite.suiteKey}
                        onClick={() =>
                          setActiveSuiteKey((prev) =>
                            prev === suite.suiteKey ? "all" : suite.suiteKey
                          )
                        }
                        className={`cursor-pointer transition hover:bg-slate-800/35 ${
                          activeSuiteKey === suite.suiteKey ? "bg-indigo-950/30" : ""
                        }`}
                      >
                        <td className="whitespace-nowrap px-4 py-2.5 font-medium text-slate-100">
                          {suite.suiteLabel}
                        </td>
                        <td className="px-3 py-2.5 text-center font-mono text-slate-300">
                          {suite.runsCount}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-center font-mono">
                          <span className="text-cyan-300">{suite.winsA}</span>
                          <span className="text-slate-600"> / </span>
                          <span className="text-slate-300">{suite.ties}</span>
                          <span className="text-slate-600"> / </span>
                          <span className="text-indigo-300">{suite.winsB}</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                          <span className="text-cyan-200">{pct(suite.avgFaithA)}</span>
                          <span className="text-slate-600"> / </span>
                          <span className="text-indigo-200">{pct(suite.avgFaithB)}</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                          <span className="text-cyan-200">{pct(suite.avgRelA)}</span>
                          <span className="text-slate-600"> / </span>
                          <span className="text-indigo-200">{pct(suite.avgRelB)}</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                          <span className="text-cyan-200">{pct(suite.avgCitA)}</span>
                          <span className="text-slate-600"> / </span>
                          <span className="text-indigo-200">{pct(suite.avgCitB)}</span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-slate-300">
                          {suite.avgTtftA ? formatDurationMs(suite.avgTtftA) : "—"} /{" "}
                          {suite.avgTtftB ? formatDurationMs(suite.avgTtftB) : "—"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-slate-300">
                          {formatDurationMs(suite.avgTotalMsA)} /{" "}
                          {formatDurationMs(suite.avgTotalMsB)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-slate-400">
                          {Math.round(suite.avgInputTokensA)} / {Math.round(suite.avgInputTokensB)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-right font-mono text-emerald-300">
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
          onPublished={(created) => {
            const { payload: _payload, conclusions_md: _conclusions, ...summary } = created;
            setSavedReports((prev) => [summary, ...prev.filter((item) => item.id !== summary.id)]);
            setSavedReportsError(null);
          }}
          onOpenReport={(target) => onNavigate(`/results/${encodeURIComponent(target)}`)}
        />
      )}

      <ConfirmModal
        open={confirmDeleteOpen}
        title="Delete benchmark report?"
        description={`Permanently delete "${reportDetail?.title ?? "this benchmark report"}"? Source Arena runs are unaffected, but this report URL will stop working.`}
        confirmLabel={deletingReport ? "Deleting..." : "Delete Report"}
        onCancel={() => {
          if (!deletingReport) {
            setConfirmDeleteOpen(false);
          }
        }}
        onConfirm={() => void handleConfirmDeleteReport()}
      />
    </div>
  );
}
