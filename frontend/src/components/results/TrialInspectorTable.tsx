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
        className="inline-flex max-w-[140px] items-center gap-1 truncate rounded-full bg-[var(--side-a-soft)] px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[var(--side-a)]"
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
        className="inline-flex max-w-[140px] items-center gap-1 truncate rounded-full bg-[var(--side-b-soft)] px-2.5 py-0.5 font-mono text-[11px] font-semibold text-[var(--side-b)]"
      >
        {text}
      </span>
    );
  }
  if (winner === "tie") {
    return (
      <span className="inline-flex items-center rounded-full bg-[var(--bg-surface-elevated)] px-2.5 py-0.5 font-mono text-[11px] font-medium text-[var(--text-secondary)]">
        Tie
      </span>
    );
  }
  return <span className="text-xs text-[var(--text-muted)]">—</span>;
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
    <span className="inline-flex items-center rounded-full bg-[var(--status-danger-soft)] px-2 py-0.5 font-mono text-[10px] font-medium text-[var(--status-danger)]">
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
      className={`rounded-xl border px-2.5 py-1.5 text-[11px] ${
        isNearMiss
          ? "border-[var(--border-subtle)] bg-[var(--status-warning-soft)]"
          : "border-[var(--border-subtle)] bg-[var(--bg-surface)]"
      }`}
    >
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-2 text-left"
      >
        <span className="font-mono text-[var(--text-primary)]">
          #{chunk.final_rank}
          <span className="text-[var(--text-muted)]"> (raw #{chunk.raw_rank})</span>
          {chunk.page_number !== null && (
            <span className="ml-1.5 text-[var(--side-a)]">p.{chunk.page_number}</span>
          )}
          {chunk.section_path && (
            <span className="ml-1.5 truncate text-[var(--text-muted)]">· {chunk.section_path}</span>
          )}
        </span>
        <span className="font-mono text-[10px] text-[var(--text-muted)]">
          {chunk.dense_score !== null && `D:${chunk.dense_score.toFixed(3)} `}
          {chunk.sparse_score !== null && `S:${chunk.sparse_score.toFixed(3)} `}
          RRF:{chunk.rrf_score.toFixed(4)}
          {chunk.rerank_score !== null && ` · RR:${chunk.rerank_score.toFixed(3)}`}
          {` · ${chunk.token_count}t`}
        </span>
      </button>
      {expanded && (
        <pre className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap rounded-lg border border-[var(--border-subtle)] bg-[var(--code-bg)] p-2 font-mono text-[10px] leading-relaxed text-[var(--text-secondary)]">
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
  tone: "sideA" | "sideB";
}) {
  const [open, setOpen] = useState(false);
  const nearMisses = snapshot.near_miss_chunks ?? [];
  const tel = snapshot.telemetry;

  return (
    <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 text-[11px]">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-2 text-left"
      >
        <span
          className={
            tone === "sideA"
              ? "font-medium text-[var(--side-a)]"
              : "font-medium text-[var(--side-b)]"
          }
        >
          {label}: {snapshot.chunks.length} chunks
          {nearMisses.length > 0 ? ` · ${nearMisses.length} near-miss` : ""}
        </span>
        <span className="font-mono text-[10px] text-[var(--text-muted)]">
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
              <div className="flex items-center gap-2 pt-1 font-mono text-[10px] uppercase tracking-wider text-[var(--status-warning)]">
                <span className="h-px flex-1 bg-[var(--border-strong)]" />
                <span>Near-Miss Cutoff Window</span>
                <span className="h-px flex-1 bg-[var(--border-strong)]" />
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
    <section className="overflow-hidden rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] [box-shadow:var(--shadow-pane)]">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-4 py-3">
        <div>
          <h2 className="text-[13px] font-medium text-[var(--text-secondary)]">
            Per-query trial inspector ({runs.length})
          </h2>
          <p className="text-[11px] text-[var(--text-muted)]">
            Click any row to compare Side A vs Side B responses, citations, and Judge notes
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
            <input
              type="text"
              value={searchQuery}
              onChange={(event) => onSearchQueryChange(event.target.value)}
              placeholder="Filter queries or answers..."
              className="h-8 w-52 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] pl-8 pr-3 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none"
            />
          </div>

          <div className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5 text-[11px]">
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
                className={`cursor-pointer rounded-full px-2.5 py-1 font-medium transition ${
                  winnerFilter === id
                    ? "bg-[var(--side-b-soft)] text-[var(--side-b)]"
                    : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {abstentionCount > 0 && (
            <div className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5 text-[11px]">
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
                  className={`cursor-pointer rounded-full px-2.5 py-1 font-medium transition ${
                    queryTypeFilter === id
                      ? "bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
                      : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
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
            className="h-8 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 text-xs text-[var(--text-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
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
          <thead className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[11px] font-medium text-[var(--text-muted)]">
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
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {runs.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-4 py-10 text-center">
                  <div className="space-y-2">
                    <p className="text-xs text-[var(--text-muted)]">
                      No benchmark trials match the active search or filter criteria.
                    </p>
                    <button
                      type="button"
                      onClick={onResetFilters}
                      className="inline-flex cursor-pointer items-center rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--text-primary)] transition hover:bg-[var(--bg-hover)]"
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
                      className={`cursor-pointer transition hover:bg-[var(--bg-hover)] ${
                        isExpanded ? "bg-[var(--bg-surface-elevated)]" : ""
                      }`}
                    >
                      <td className="px-3 py-2.5 text-[var(--text-muted)]">
                        <ChevronDown
                          className={`h-3.5 w-3.5 transition-transform ${
                            isExpanded ? "rotate-180 text-[var(--accent-primary)]" : ""
                          }`}
                        />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-[var(--text-secondary)]">
                        {run.suiteLabel}
                      </td>
                      <td className="max-w-md px-3 py-2.5 text-[var(--text-primary)]">
                        <div className="line-clamp-2 leading-snug">
                          {run.isAbstentionProbe && (
                            <span className="mr-1.5 inline-block rounded-full bg-[var(--status-warning-soft)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--status-warning)]">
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
                        <span className="text-[var(--side-a)]">
                          {pctInt(run.evalA?.answerRelevancy ?? null)}
                        </span>
                        <span className="text-[var(--text-muted)]"> / </span>
                        <span className="text-[var(--side-b)]">
                          {pctInt(run.evalB?.answerRelevancy ?? null)}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                        <span className="text-[var(--side-a)]">
                          {pctInt(run.evalA?.faithfulness ?? null)}
                        </span>
                        <span className="text-[var(--text-muted)]"> / </span>
                        <span className="text-[var(--side-b)]">
                          {pctInt(run.evalB?.faithfulness ?? null)}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono">
                        <span className="text-[var(--side-a)]">
                          {pctInt(run.evalA?.citationAccuracy ?? null)}
                        </span>
                        <span className="text-[var(--text-muted)]"> / </span>
                        <span className="text-[var(--side-b)]">
                          {pctInt(run.evalB?.citationAccuracy ?? null)}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-right font-mono text-[var(--text-secondary)]">
                        {formatDurationMs(run.metricsA.totalMs)} /{" "}
                        {formatDurationMs(run.metricsB.totalMs)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-2.5 text-right font-mono text-[var(--status-success)]">
                        ${runTotalCostUsd(run).toFixed(5)}
                      </td>
                    </tr>

                    {isExpanded && (
                      <tr className="bg-[var(--bg-surface)]">
                        <td colSpan={9} className="p-3 sm:p-4">
                          <div className="sticky left-0 max-w-[calc(100vw-3rem)] space-y-3 md:static md:max-w-none">
                            {run.reasoning && (
                              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--side-b-soft)] px-3.5 py-2.5 text-xs">
                                <div className="text-[var(--text-primary)]">
                                  <span className="font-semibold text-[var(--side-b)]">
                                    Judge verdict:{" "}
                                  </span>
                                  {run.reasoning}
                                </div>
                                <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-[var(--text-muted)]">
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
                                      className="inline-flex items-center gap-1 text-[var(--accent-primary)] underline hover:opacity-80"
                                    >
                                      <span>Open in Langfuse</span>
                                      <ExternalLink className="h-3 w-3" />
                                    </a>
                                  )}
                                </div>
                              </div>
                            )}

                            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                              <div className="space-y-2.5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-3.5">
                                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="font-semibold text-[var(--side-a)]">
                                      Side A · {sideALabel}
                                    </span>
                                    <FailureBadge bucket={run.failureA} />
                                  </div>
                                  <span className="font-mono text-[11px] text-[var(--text-muted)]">
                                    TTFT{" "}
                                    {run.metricsA.ttftMs
                                      ? formatDurationMs(run.metricsA.ttftMs)
                                      : "—"}{" "}
                                    · Total {formatDurationMs(run.metricsA.totalMs)} ·{" "}
                                    {run.metricsA.inputTokens}→{run.metricsA.outputTokens} tok
                                  </span>
                                </div>
                                <div className="chunkme-prose max-w-none text-[13px] leading-relaxed">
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
                                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 text-[11px] text-[var(--text-secondary)]">
                                    <div className="mb-1 font-mono text-[var(--side-a)]">
                                      Faith {pctInt(run.evalA.faithfulness)} · Rel{" "}
                                      {pctInt(run.evalA.answerRelevancy)} · Cit{" "}
                                      {pctInt(run.evalA.citationAccuracy)} ({run.evalA.totalCitations}{" "}
                                      refs)
                                    </div>
                                    <p className="leading-relaxed text-[var(--text-muted)]">
                                      {run.evalA.notes}
                                    </p>
                                  </div>
                                )}
                                {run.retrievalA && (
                                  <RetrievalDrilldownPanel
                                    label="Side A Retrieved & Near-Miss Chunks"
                                    snapshot={run.retrievalA}
                                    tone="sideA"
                                  />
                                )}
                              </div>

                              <div className="space-y-2.5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-3.5">
                                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="font-semibold text-[var(--side-b)]">
                                      Side B · {sideBLabel}
                                    </span>
                                    <FailureBadge bucket={run.failureB} />
                                  </div>
                                  <span className="font-mono text-[11px] text-[var(--text-muted)]">
                                    TTFT{" "}
                                    {run.metricsB.ttftMs
                                      ? formatDurationMs(run.metricsB.ttftMs)
                                      : "—"}{" "}
                                    · Total {formatDurationMs(run.metricsB.totalMs)} ·{" "}
                                    {run.metricsB.inputTokens}→{run.metricsB.outputTokens} tok
                                  </span>
                                </div>
                                <div className="chunkme-prose max-w-none text-[13px] leading-relaxed">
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
                                  <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 text-[11px] text-[var(--text-secondary)]">
                                    <div className="mb-1 font-mono text-[var(--side-b)]">
                                      Faith {pctInt(run.evalB.faithfulness)} · Rel{" "}
                                      {pctInt(run.evalB.answerRelevancy)} · Cit{" "}
                                      {pctInt(run.evalB.citationAccuracy)} ({run.evalB.totalCitations}{" "}
                                      refs)
                                    </div>
                                    <p className="leading-relaxed text-[var(--text-muted)]">
                                      {run.evalB.notes}
                                    </p>
                                  </div>
                                )}
                                {(run.retrievalB ?? run.retrievalA) && (
                                  <RetrievalDrilldownPanel
                                    label="Side B Retrieved & Near-Miss Chunks"
                                    snapshot={(run.retrievalB ?? run.retrievalA)!}
                                    tone="sideB"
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
