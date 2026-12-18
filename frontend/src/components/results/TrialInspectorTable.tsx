import { ChevronDown, ExternalLink, Search } from "lucide-react";
import { Fragment, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type {
  FailureBucketName,
  RetrievalSnapshot,
  RetrievedChunk,
} from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import {
  SafeMarkdownImage,
  SafeMarkdownLink,
  safeMarkdownUrlTransform,
  sanitizeExternalHttpUrl,
} from "../../utils/safeMarkdown";
import { runTotalCostUsd, type ParsedArenaResultRun } from "./parseResultsJson";

export type SortKey = "default" | "relevancy_gap" | "latency" | "cost";
export type WinnerFilter = "all" | "a" | "tie" | "b";
export type QueryTypeFilter = "all" | "answerable" | "abstention";

interface TrialInspectorTableProps {
  runs: ParsedArenaResultRun[];
  sideALabel: string;
  sideBLabel: string;
  abstentionCount: number;
  expandedRunId: string | null;
  onToggleExpand: (runId: string) => void;
  searchQuery: string;
  onSearchQueryChange: (value: string) => void;
  winnerFilter: WinnerFilter;
  onWinnerFilterChange: (value: WinnerFilter) => void;
  queryTypeFilter: QueryTypeFilter;
  onQueryTypeFilterChange: (value: QueryTypeFilter) => void;
  sortBy: SortKey;
  onSortByChange: (value: SortKey) => void;
  onResetFilters: () => void;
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
        <span
          className={
            tone === "cyan" ? "font-medium text-cyan-300" : "font-medium text-indigo-300"
          }
        >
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

export function TrialInspectorTable({
  runs,
  sideALabel,
  sideBLabel,
  abstentionCount,
  expandedRunId,
  onToggleExpand,
  searchQuery,
  onSearchQueryChange,
  winnerFilter,
  onWinnerFilterChange,
  queryTypeFilter,
  onQueryTypeFilterChange,
  sortBy,
  onSortByChange,
  onResetFilters,
}: TrialInspectorTableProps) {
  return (
    <section className="overflow-hidden rounded-2xl border border-slate-800/90 bg-slate-900/55">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Per-Query Trial Inspector ({runs.length})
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
              onChange={(event) => onSearchQueryChange(event.target.value)}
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
                onClick={() => onWinnerFilterChange(id)}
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

          {abstentionCount > 0 && (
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
                  onClick={() => onQueryTypeFilterChange(id)}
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
            onChange={(event) => onSortByChange(event.target.value as SortKey)}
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
            {runs.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-4 py-10 text-center">
                  <div className="space-y-2">
                    <p className="text-xs text-slate-400">
                      No benchmark trials match the active search or filter criteria.
                    </p>
                    <button
                      type="button"
                      onClick={onResetFilters}
                      className="inline-flex items-center rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-cyan-200 transition hover:border-cyan-500/45 hover:text-cyan-100"
                    >
                      Reset filters
                    </button>
                  </div>
                </td>
              </tr>
            ) : (
              runs.map((run) => {
                const isExpanded = expandedRunId === run.id;
                const safeTraceUrl = sanitizeExternalHttpUrl(run.langfuseTraceUrl);
                return (
                  <Fragment key={run.id}>
                    <tr
                      data-result-run-id={run.id}
                      onClick={() => onToggleExpand(run.id)}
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
                                  {safeTraceUrl && (
                                    <a
                                      href={safeTraceUrl}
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
                                    TTFT{" "}
                                    {run.metricsA.ttftMs
                                      ? formatDurationMs(run.metricsA.ttftMs)
                                      : "—"}{" "}
                                    · Total {formatDurationMs(run.metricsA.totalMs)} ·{" "}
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
                                      {pctInt(run.evalA.citationAccuracy)} ({run.evalA.totalCitations}{" "}
                                      refs)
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
                                    TTFT{" "}
                                    {run.metricsB.ttftMs
                                      ? formatDurationMs(run.metricsB.ttftMs)
                                      : "—"}{" "}
                                    · Total {formatDurationMs(run.metricsB.totalMs)} ·{" "}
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
                                      {pctInt(run.evalB.citationAccuracy)} ({run.evalB.totalCitations}{" "}
                                      refs)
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
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
