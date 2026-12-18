import {
  ArrowLeft,
  Award,
  BarChart3,
  ChevronDown,
  Download,
  FileJson2,
  Loader2,
  RotateCcw,
  Scale,
  Search,
  Timer,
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
import { formatDurationMs } from "../../utils/format";
import {
  SafeMarkdownImage,
  SafeMarkdownLink,
  safeMarkdownUrlTransform,
} from "../../utils/safeMarkdown";
import {
  QuerySuiteHeatmap,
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

export function ResultsReportPage({ onOpenWorkbench }: ResultsReportPageProps) {
  const [dataset, setDataset] = useState<ParsedResultsDataset | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isCustomDataset, setIsCustomDataset] = useState(false);
  const [draggingJson, setDraggingJson] = useState(false);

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

  const loadDefaultDataset = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await fetch("/data/results.json");
      if (!response.ok) {
        throw new Error(`HTTP ${response.status} loading default benchmark results.`);
      }
      const raw: unknown = await response.json();
      const parsed = parseResultsPayload(raw, "data-tests/results.json");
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
      setError(err instanceof Error ? err.message : "Failed to load benchmark results.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDefaultDataset();
  }, [loadDefaultDataset]);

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
            Drop Langfuse or Batch Scorecard JSON to visualize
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

            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-indigo-500/35 bg-indigo-500/15 text-indigo-300">
                <BarChart3 className="h-4 w-4" />
              </span>
              <div>
                <h1 className="text-sm font-bold tracking-tight text-slate-100 sm:text-base">
                  ChunkMe Experiment Results
                </h1>
                <p className="text-[11px] text-slate-400">
                  Source:{" "}
                  <span className="font-mono text-slate-300">
                    {dataset?.sourceLabel ?? "data-tests/results.json"}
                  </span>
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
                onClick={() => void loadDefaultDataset()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 font-medium text-slate-300 transition hover:border-slate-700 hover:text-white"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Reset Default</span>
              </button>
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
            className="rounded-xl border border-rose-500/40 bg-rose-950/35 px-4 py-3 text-sm text-rose-200"
          >
            {error}
          </div>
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
                                      <div className="font-mono text-[11px] text-slate-400">
                                        {run.judgeModel && `${run.judgeModel} · `}
                                        {run.evalMs !== null && formatDurationMs(run.evalMs)}
                                        {run.traceId && ` · trace:${run.traceId.slice(0, 8)}`}
                                      </div>
                                    </div>
                                  )}

                                  <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                                    <div className="space-y-2 rounded-xl border border-cyan-500/30 bg-slate-900/70 p-3.5">
                                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
                                        <span className="font-semibold text-cyan-200">
                                          Side A · {sideALabel}
                                        </span>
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
                                    </div>

                                    <div className="space-y-2 rounded-xl border border-indigo-500/30 bg-slate-900/70 p-3.5">
                                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
                                        <span className="font-semibold text-indigo-200">
                                          Side B · {sideBLabel}
                                        </span>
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
    </div>
  );
}
