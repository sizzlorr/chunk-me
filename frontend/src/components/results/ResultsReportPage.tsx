import {
  ArrowLeft,
  Award,
  BarChart3,
  Check,
  ChevronDown,
  Download,
  ExternalLink,
  FileJson2,
  FolderOpen,
  Globe,
  Link2,
  Loader2,
  Lock,
  Pencil,
  RotateCcw,
  Scale,
  Search,
  Timer,
  Trash2,
  Upload,
} from "lucide-react";
import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiClient, type StoredAuth } from "../../api/client";
import type {
  BenchmarkReportDetail,
  BenchmarkReportSummary,
  FailureBucketName,
  RetrievalSnapshot,
  RetrievedChunk,
} from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import {
  SafeMarkdownImage,
  SafeMarkdownLink,
  safeMarkdownUrlTransform,
} from "../../utils/safeMarkdown";
import { ConfirmModal } from "../ui/ConfirmModal";
import { copyText } from "../ui/CopyButton";
import {
  FailureTaxonomyChart,
  QualityCostParetoChart,
  QuerySuiteHeatmap,
  StageLatencyChart,
  SuiteLatencyChart,
  SuiteQualityChart,
  SuiteVerdictChart,
} from "./ResultsCharts";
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

type SortKey = "default" | "relevancy_gap" | "latency" | "cost";
type WinnerFilter = "all" | "a" | "tie" | "b";
type QueryTypeFilter = "all" | "answerable" | "abstention";

function pct(value: number | null): string {
  return value === null ? "—" : `${(value * 100).toFixed(1)}%`;
}

function pctInt(value: number | null): string {
  return value === null ? "—" : `${Math.round(value * 100)}%`;
}

function WinnerBadge({
  winner,
  sideALabel,
  sideBLabel,
}: {
  winner: "a" | "b" | "tie" | null;
  sideALabel: string;
  sideBLabel: string;
}) {
  const firstWordA = sideALabel.split(" ")[0];
  const firstWordB = sideBLabel.split(" ")[0];
  const sharesFirstWord = Boolean(firstWordA && firstWordA === firstWordB);

  if (winner === "a") {
    const text = sharesFirstWord ? "Side A" : `${firstWordA} (A)`;
    return (
      <span
        title={sideALabel}
        className="inline-flex max-w-[140px] items-center gap-1 truncate rounded-full border border-cyan-500/40 bg-cyan-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-cyan-200"
      >
        {text}
      </span>
    );
  }
  if (winner === "b") {
    const text = sharesFirstWord ? "Side B" : `${firstWordB} (B)`;
    return (
      <span
        title={sideBLabel}
        className="inline-flex max-w-[140px] items-center gap-1 truncate rounded-full border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-indigo-200"
      >
        {text}
      </span>
    );
  }
  if (winner === "tie") {
    return (
      <span className="inline-flex items-center rounded-full border border-slate-700 bg-slate-800/80 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-300">
        Tie
      </span>
    );
  }
  return <span className="text-xs text-slate-500">—</span>;
}

function FailureBadge({ bucket }: { bucket: FailureBucketName | null }) {
  if (!bucket) {
    return null;
  }
  const labels: Record<FailureBucketName, string> = {
    reranker_demotion: "Reranker Demotion",
    cutoff_miss: "Cutoff Miss",
    retrieval_or_chunking_miss: "Retrieval / Chunking Miss",
    synthesis_or_citation_error: "Synthesis / Citation Error",
    abstention_error: "Abstention Error",
  };
  return (
    <span className="inline-flex items-center rounded border border-rose-500/40 bg-rose-500/15 px-1.5 py-0.5 font-mono text-[10px] font-medium text-rose-200">
      {labels[bucket]}
    </span>
  );
}

function ChunkRowCard({
  chunk,
  isNearMiss,
}: {
  chunk: RetrievedChunk;
  isNearMiss?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <div
      className={`rounded-lg border px-2.5 py-1.5 text-[11px] ${
        isNearMiss
          ? "border-amber-500/35 bg-amber-950/20"
          : "border-slate-800/90 bg-slate-950/70"
      }`}
    >
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full flex-wrap items-center justify-between gap-2 text-left"
      >
        <span className="font-mono text-slate-200">
          #{chunk.final_rank}
          <span className="text-slate-500"> (raw #{chunk.raw_rank})</span>
          {chunk.page_number !== null && (
            <span className="ml-1.5 text-cyan-300">p.{chunk.page_number}</span>
          )}
          {chunk.section_path && (
            <span className="ml-1.5 truncate text-slate-400">· {chunk.section_path}</span>
          )}
        </span>
        <span className="font-mono text-[10px] text-slate-400">
          {chunk.dense_score !== null && `D:${chunk.dense_score.toFixed(3)} `}
          {chunk.sparse_score !== null && `S:${chunk.sparse_score.toFixed(3)} `}
          RRF:{chunk.rrf_score.toFixed(4)}
          {chunk.rerank_score !== null && ` · RR:${chunk.rerank_score.toFixed(3)}`}
          {` · ${chunk.token_count}t`}
        </span>
      </button>
      {expanded && (
        <pre className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap rounded border border-slate-800 bg-slate-950 p-2 font-mono text-[10px] leading-relaxed text-slate-300">
          {chunk.content}
        </pre>
      )}
    </div>
  );
}

function RetrievalDrilldownPanel({
  label,
  snapshot,
  tone,
}: {
  label: string;
  snapshot: RetrievalSnapshot;
  tone: "cyan" | "indigo";
}) {
  const [open, setOpen] = useState(false);
  const nearMisses = snapshot.near_miss_chunks ?? [];
  const tel = snapshot.telemetry;

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-[11px]">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full flex-wrap items-center justify-between gap-2 text-left"
      >
        <span className={tone === "cyan" ? "font-medium text-cyan-300" : "font-medium text-indigo-300"}>
          {label}: {snapshot.chunks.length} chunks
          {nearMisses.length > 0 ? ` · ${nearMisses.length} near-miss` : ""}
        </span>
        <span className="font-mono text-[10px] text-slate-400">
          embed {formatDurationMs(tel.embed_ms)} · db {formatDurationMs(tel.db_search_ms)} · rerank{" "}
          {formatDurationMs(tel.rerank_ms)}
          {tel.reranker_model ? ` (${tel.reranker_model})` : ""}
        </span>
      </button>
      {open && (
        <div className="mt-2 space-y-1.5">
          {snapshot.chunks.map((chunk) => (
            <ChunkRowCard key={`ret-${chunk.chunk_id}-${chunk.final_rank}`} chunk={chunk} />
          ))}
          {nearMisses.length > 0 && (
            <>
              <div className="flex items-center gap-2 pt-1 font-mono text-[10px] uppercase tracking-wider text-amber-300">
                <span className="h-px flex-1 bg-amber-500/35" />
                <span>Near-Miss Cutoff Window</span>
                <span className="h-px flex-1 bg-amber-500/35" />
              </div>
              {nearMisses.map((chunk) => (
                <ChunkRowCard
                  key={`nm-${chunk.chunk_id}-${chunk.final_rank}`}
                  chunk={chunk}
                  isNearMiss
                />
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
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
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isCustomDataset, setIsCustomDataset] = useState(false);
  const [draggingJson, setDraggingJson] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [editingReport, setEditingReport] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editConclusions, setEditConclusions] = useState("");
  const [editIsPublic, setEditIsPublic] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deletingReport, setDeletingReport] = useState(false);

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
    } else {
      setSavedReports([]);
    }

    if (showcaseResult.status === "fulfilled") {
      try {
        const parsed = parseResultsPayload(showcaseResult.value, "data-tests/results.json");
        setDataset(parsed);
        setSideALabel(parsed.defaultSideALabel);
        setSideBLabel(parsed.defaultSideBLabel);
        setActiveSuiteKey("all");
        setWinnerFilter("all");
        setQueryTypeFilter("all");
        setSearchQuery("");
        setExpandedRunId(null);
        setIsCustomDataset(false);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to parse benchmark results.");
      }
    } else {
      const reason = showcaseResult.reason;
      setError(reason instanceof Error ? reason.message : "Failed to load benchmark results.");
    }
    setLoading(false);
  }, []);

  const loadReportDetail = useCallback(async (idOrSlug: string) => {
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
      setEditTitle(detail.title);
      setEditConclusions(detail.conclusions_md);
      setEditIsPublic(detail.is_public);
      setActiveSuiteKey("all");
      setWinnerFilter("all");
      setQueryTypeFilter("all");
      setSearchQuery("");
      setExpandedRunId(null);
      setIsCustomDataset(false);
      document.title = `${detail.title} — ChunkMe`;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Benchmark report could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, []);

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
      setDataset(parsed);
      setSideALabel(parsed.defaultSideALabel);
      setSideBLabel(parsed.defaultSideBLabel);
      setActiveSuiteKey("all");
      setWinnerFilter("all");
      setQueryTypeFilter("all");
      setSearchQuery("");
      setExpandedRunId(null);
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
    if (!Array.from(event.dataTransfer.types).includes("Files")) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current += 1;
    setDraggingJson(true);
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    if (Array.from(event.dataTransfer.types).includes("Files")) {
      event.preventDefault();
    }
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    if (!Array.from(event.dataTransfer.types).includes("Files")) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setDraggingJson(false);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    if (!Array.from(event.dataTransfer.types).includes("Files")) {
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

  async function handleSaveReportEdits() {
    if (!reportDetail) {
      return;
    }
    setSavingEdit(true);
    setEditError(null);
    try {
      const updated = await apiClient.updateResult(reportDetail.slug ?? reportDetail.id, {
        title: editTitle.trim(),
        conclusions_md: editConclusions,
        ...(auth?.role === "admin" ? { is_public: editIsPublic } : {}),
      });
      setReportDetail(updated);
      setEditTitle(updated.title);
      setEditConclusions(updated.conclusions_md);
      setEditIsPublic(updated.is_public);
      setEditingReport(false);
      document.title = `${updated.title} — ChunkMe`;
    } catch (err) {
      setEditError(err instanceof Error ? err.message : "Failed to save report updates.");
    } finally {
      setSavingEdit(false);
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

  const canManageReport = Boolean(
    reportDetail && (reportDetail.is_owner || auth?.role === "admin")
  );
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
                    {reportDetail ? reportDetail.title : "ChunkMe Experiment Results"}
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
                      <span className="font-mono text-cyan-300">{dataset.modelsUsed.join(", ")}</span>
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
                <button
                  type="button"
                  onClick={() => {
                    setEditError(null);
                    setEditingReport((prev) => !prev);
                  }}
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

        {!reportIdOrSlug && savedReports.length > 0 && (
          <section className="rounded-2xl border border-slate-800/90 bg-slate-900/50 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                  Saved Benchmark Reports ({savedReports.length})
                </h2>
                <p className="text-[11px] text-slate-400">
                  Persisted self-contained reports stored in PostgreSQL
                </p>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
              {savedReports.map((item) => {
                const target = item.slug ?? item.id;
                const failTotal = item.failure_taxonomy.combined.total_failures;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onNavigate(`/results/${encodeURIComponent(target)}`)}
                    className="flex flex-col justify-between rounded-xl border border-slate-800/90 bg-slate-950/65 p-3.5 text-left transition hover:border-cyan-500/45 hover:bg-slate-900/80"
                  >
                    <div className="space-y-1.5">
                      <div className="flex items-start justify-between gap-2">
                        <span className="line-clamp-2 text-sm font-semibold text-slate-100">
                          {item.title}
                        </span>
                        <span
                          className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${
                            item.is_public
                              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                              : "border-slate-700 bg-slate-900 text-slate-300"
                          }`}
                        >
                          {item.is_public ? (
                            <Globe className="h-2.5 w-2.5" />
                          ) : (
                            <Lock className="h-2.5 w-2.5" />
                          )}
                          <span>{item.is_public ? "Public" : "Private"}</span>
                        </span>
                      </div>
                      <p className="truncate font-mono text-[11px] text-slate-400">
                        {item.document_filename}
                      </p>
                    </div>
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2 font-mono text-[11px] text-slate-400">
                      <span>
                        {item.run_count} runs · ${item.total_cost_usd.toFixed(4)}
                      </span>
                      <span className={failTotal > 0 ? "text-rose-300" : "text-emerald-300"}>
                        {failTotal > 0 ? `${failTotal} failures` : "0 failures"}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </section>
        )}

        {reportDetail && (editingReport || reportDetail.conclusions_md.trim().length > 0) && (
          <section className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
            {editingReport ? (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-indigo-300">
                    Edit Benchmark Report
                  </h2>
                </div>
                {editError && (
                  <div className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-2 text-xs text-rose-200">
                    {editError}
                  </div>
                )}
                <div className="space-y-2">
                  <label className="block space-y-1 text-xs">
                    <span className="font-medium text-slate-300">Report Title</span>
                    <input
                      type="text"
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      maxLength={200}
                      className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    />
                  </label>
                  <label className="block space-y-1 text-xs">
                    <span className="font-medium text-slate-300">Conclusions (Markdown)</span>
                    <textarea
                      value={editConclusions}
                      onChange={(e) => setEditConclusions(e.target.value)}
                      rows={6}
                      className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    />
                  </label>
                  {auth?.role === "admin" && (
                    <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                      <input
                        type="checkbox"
                        checked={editIsPublic}
                        onChange={(e) => setEditIsPublic(e.target.checked)}
                        className="rounded border-slate-700 bg-slate-950 text-cyan-500"
                      />
                      <span>Publicly visible at /results/{reportDetail.slug ?? reportDetail.id}</span>
                    </label>
                  )}
                </div>
                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setEditingReport(false)}
                    className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-300 hover:text-white"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={savingEdit || !editTitle.trim()}
                    onClick={() => void handleSaveReportEdits()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/20 px-3 py-1.5 text-xs font-semibold text-cyan-100 hover:bg-cyan-500/30 disabled:opacity-50"
                  >
                    {savingEdit && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    <span>Save Changes</span>
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-2">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                  Experiment Conclusions
                </h2>
                <div className="prose prose-invert prose-sm max-w-none text-xs leading-relaxed text-slate-200">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    skipHtml
                    urlTransform={safeMarkdownUrlTransform}
                    components={{
                      img: SafeMarkdownImage,
                      a: SafeMarkdownLink,
                    }}
                  >
                    {reportDetail.conclusions_md}
                  </ReactMarkdown>
                </div>
              </div>
            )}
          </section>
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

            {/* Filterable & Expandable Per-Run Explorer */}
            <section className="overflow-hidden rounded-2xl border border-slate-800/90 bg-slate-900/55">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
                <div>
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                    Per-Query Trial Inspector ({filteredRuns.length})
                  </h2>
                  <p className="text-[11px] text-slate-400">
                    Click any row to compare Side A vs Side B responses, citations, and Judge notes
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(event) => setSearchQuery(event.target.value)}
                      placeholder="Filter queries or answers..."
                      className="h-8 w-52 rounded-lg border border-slate-800 bg-slate-950 pl-8 pr-2.5 text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                    />
                  </div>

                  <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
                    {(
                      [
                        ["all", "All"],
                        ["a", "Side A"],
                        ["tie", "Tie"],
                        ["b", "Side B"],
                      ] as const
                    ).map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => setWinnerFilter(id)}
                        className={`rounded-md px-2 py-1 font-medium transition ${
                          winnerFilter === id
                            ? "bg-indigo-500/20 text-indigo-200"
                            : "text-slate-400 hover:text-slate-200"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  {overallSummary.abstentionCount > 0 && (
                    <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
                      {(
                        [
                          ["all", "All Types"],
                          ["answerable", "Answerable"],
                          ["abstention", "Abstention"],
                        ] as const
                      ).map(([id, label]) => (
                        <button
                          key={id}
                          type="button"
                          onClick={() => setQueryTypeFilter(id)}
                          className={`rounded-md px-2 py-1 font-medium transition ${
                            queryTypeFilter === id
                              ? "bg-amber-500/20 text-amber-200"
                              : "text-slate-400 hover:text-slate-200"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  )}

                  <select
                    aria-label="Sort trials"
                    value={sortBy}
                    onChange={(event) => setSortBy(event.target.value as SortKey)}
                    className="h-8 rounded-lg border border-slate-800 bg-slate-950 px-2.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
                  >
                    <option value="default">Sort: Suite &amp; Order</option>
                    <option value="relevancy_gap">Sort: Relevancy Gap</option>
                    <option value="latency">Sort: Slowest First</option>
                    <option value="cost">Sort: Highest Cost</option>
                  </select>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800/90 bg-slate-950/60 text-[11px] uppercase text-slate-400">
                    <tr>
                      <th className="w-8 px-3 py-2.5" />
                      <th className="px-3 py-2.5">Suite</th>
                      <th className="px-3 py-2.5">Query</th>
                      <th className="px-3 py-2.5 text-center">Winner</th>
                      <th className="px-3 py-2.5 text-right">Rel (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Faith (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Cit (A / B)</th>
                      <th className="px-3 py-2.5 text-right">Total ms (A / B)</th>
                      <th className="px-4 py-2.5 text-right">Cost</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {filteredRuns.map((run) => {
                      const isExpanded = expandedRunId === run.id;
                      return (
                        <Fragment key={run.id}>
                          <tr
                            data-result-run-id={run.id}
                            onClick={() =>
                              setExpandedRunId((prev) => (prev === run.id ? null : run.id))
                            }
                            className={`cursor-pointer transition hover:bg-slate-800/35 ${
                              isExpanded ? "bg-slate-800/45" : ""
                            }`}
                          >
                            <td className="px-3 py-2.5 text-slate-400">
                              <ChevronDown
                                className={`h-3.5 w-3.5 transition-transform ${
                                  isExpanded ? "rotate-180 text-cyan-300" : ""
                                }`}
                              />
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-slate-300">
                              {run.suiteLabel}
                            </td>
                            <td className="max-w-md px-3 py-2.5 text-slate-100">
                              <div className="line-clamp-2 leading-snug">
                                {run.isAbstentionProbe && (
                                  <span className="mr-1.5 inline-block rounded border border-amber-500/40 bg-amber-500/15 px-1 py-0.5 font-mono text-[10px] text-amber-200">
                                    Abstention
                                  </span>
                                )}
                                {run.query}
                              </div>
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 text-center">
                              <WinnerBadge
                                winner={run.winner}
                                sideALabel={sideALabel}
                                sideBLabel={sideBLabel}
                              />
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                              <span className="text-cyan-200">
                                {pctInt(run.evalA?.answerRelevancy ?? null)}
                              </span>
                              <span className="text-slate-600"> / </span>
                              <span className="text-indigo-200">
                                {pctInt(run.evalB?.answerRelevancy ?? null)}
                              </span>
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                              <span className="text-cyan-200">
                                {pctInt(run.evalA?.faithfulness ?? null)}
                              </span>
                              <span className="text-slate-600"> / </span>
                              <span className="text-indigo-200">
                                {pctInt(run.evalB?.faithfulness ?? null)}
                              </span>
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                              <span className="text-cyan-200">
                                {pctInt(run.evalA?.citationAccuracy ?? null)}
                              </span>
                              <span className="text-slate-600"> / </span>
                              <span className="text-indigo-200">
                                {pctInt(run.evalB?.citationAccuracy ?? null)}
                              </span>
                            </td>
                            <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-slate-300">
                              {formatDurationMs(run.metricsA.totalMs)} /{" "}
                              {formatDurationMs(run.metricsB.totalMs)}
                            </td>
                            <td className="whitespace-nowrap px-4 py-2.5 text-right font-mono text-emerald-300">
                              ${runTotalCostUsd(run).toFixed(5)}
                            </td>
                          </tr>

                          {isExpanded && (
                            <tr className="bg-slate-950/75">
                              <td colSpan={9} className="p-3 sm:p-4">
                                <div className="sticky left-0 max-w-[calc(100vw-3rem)] space-y-3 md:static md:max-w-none">
                                  {run.reasoning && (
                                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-500/30 bg-indigo-950/25 px-3.5 py-2 text-xs">
                                      <div className="text-slate-200">
                                        <span className="font-semibold text-indigo-300">
                                          Judge Verdict:{" "}
                                        </span>
                                        {run.reasoning}
                                      </div>
                                      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
                                        {run.judgeModel && <span>{run.judgeModel}</span>}
                                        {run.evalMs !== null && (
                                          <span>· {formatDurationMs(run.evalMs)}</span>
                                        )}
                                        {run.traceId && <span>· trace:{run.traceId.slice(0, 8)}</span>}
                                        {run.langfuseTraceUrl && (
                                          <a
                                            href={run.langfuseTraceUrl}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="inline-flex items-center gap-1 text-cyan-300 underline hover:text-cyan-200"
                                          >
                                            <span>Open in Langfuse</span>
                                            <ExternalLink className="h-3 w-3" />
                                          </a>
                                        )}
                                      </div>
                                    </div>
                                  )}

                                  <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                                    <div className="space-y-2 rounded-xl border border-cyan-500/30 bg-slate-900/70 p-3.5">
                                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
                                        <div className="flex flex-wrap items-center gap-2">
                                          <span className="font-semibold text-cyan-200">
                                            Side A · {sideALabel}
                                          </span>
                                          <FailureBadge bucket={run.failureA} />
                                        </div>
                                        <span className="font-mono text-[11px] text-slate-400">
                                          TTFT {run.metricsA.ttftMs ? formatDurationMs(run.metricsA.ttftMs) : "—"} ·{" "}
                                          Total {formatDurationMs(run.metricsA.totalMs)} ·{" "}
                                          {run.metricsA.inputTokens}→{run.metricsA.outputTokens} tok
                                        </span>
                                      </div>
                                      <div className="prose prose-invert prose-sm max-w-none text-xs leading-relaxed text-slate-200">
                                        <ReactMarkdown
                                          remarkPlugins={[remarkGfm]}
                                          skipHtml
                                          urlTransform={safeMarkdownUrlTransform}
                                          components={{
                                            img: SafeMarkdownImage,
                                            a: SafeMarkdownLink,
                                          }}
                                        >
                                          {run.responseA || "_(No response captured in export)_"}
                                        </ReactMarkdown>
                                      </div>
                                      {run.evalA && (
                                        <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-[11px] text-slate-300">
                                          <div className="mb-1 font-mono text-cyan-300">
                                            Faith {pctInt(run.evalA.faithfulness)} · Rel{" "}
                                            {pctInt(run.evalA.answerRelevancy)} · Cit{" "}
                                            {pctInt(run.evalA.citationAccuracy)} ({run.evalA.totalCitations} refs)
                                          </div>
                                          <p className="leading-relaxed text-slate-400">
                                            {run.evalA.notes}
                                          </p>
                                        </div>
                                      )}
                                      {run.retrievalA && (
                                        <RetrievalDrilldownPanel
                                          label="Side A Retrieved & Near-Miss Chunks"
                                          snapshot={run.retrievalA}
                                          tone="cyan"
                                        />
                                      )}
                                    </div>

                                    <div className="space-y-2 rounded-xl border border-indigo-500/30 bg-slate-900/70 p-3.5">
                                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
                                        <div className="flex flex-wrap items-center gap-2">
                                          <span className="font-semibold text-indigo-200">
                                            Side B · {sideBLabel}
                                          </span>
                                          <FailureBadge bucket={run.failureB} />
                                        </div>
                                        <span className="font-mono text-[11px] text-slate-400">
                                          TTFT {run.metricsB.ttftMs ? formatDurationMs(run.metricsB.ttftMs) : "—"} ·{" "}
                                          Total {formatDurationMs(run.metricsB.totalMs)} ·{" "}
                                          {run.metricsB.inputTokens}→{run.metricsB.outputTokens} tok
                                        </span>
                                      </div>
                                      <div className="prose prose-invert prose-sm max-w-none text-xs leading-relaxed text-slate-200">
                                        <ReactMarkdown
                                          remarkPlugins={[remarkGfm]}
                                          skipHtml
                                          urlTransform={safeMarkdownUrlTransform}
                                          components={{
                                            img: SafeMarkdownImage,
                                            a: SafeMarkdownLink,
                                          }}
                                        >
                                          {run.responseB || "_(No response captured in export)_"}
                                        </ReactMarkdown>
                                      </div>
                                      {run.evalB && (
                                        <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5 text-[11px] text-slate-300">
                                          <div className="mb-1 font-mono text-indigo-300">
                                            Faith {pctInt(run.evalB.faithfulness)} · Rel{" "}
                                            {pctInt(run.evalB.answerRelevancy)} · Cit{" "}
                                            {pctInt(run.evalB.citationAccuracy)} ({run.evalB.totalCitations} refs)
                                          </div>
                                          <p className="leading-relaxed text-slate-400">
                                            {run.evalB.notes}
                                          </p>
                                        </div>
                                      )}
                                      {(run.retrievalB ?? run.retrievalA) && (
                                        <RetrievalDrilldownPanel
                                          label="Side B Retrieved & Near-Miss Chunks"
                                          snapshot={(run.retrievalB ?? run.retrievalA)!}
                                          tone="indigo"
                                        />
                                      )}
                                    </div>
                                  </div>
                                </div>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        ) : null}
      </main>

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
