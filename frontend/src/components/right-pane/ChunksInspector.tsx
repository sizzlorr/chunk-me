import { ArrowUpRight, ChevronDown, Layers } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ActiveCitationPreview, ArenaRunRead, ArenaSide, RetrievedChunk } from "../../api/types";
import { CopyButton } from "../ui/CopyButton";
import { Tooltip } from "../ui/Tooltip";
import { FigurePreview } from "./FigurePreview";

interface ChunksInspectorProps {
  run: ArenaRunRead;
  highlightedCitation: ActiveCitationPreview | null;
}

export function ChunksInspector({ run, highlightedCitation }: ChunksInspectorProps) {
  const isStrategyMode = run.retrieval_b !== null;
  const [expanded, setExpanded] = useState(
    Boolean(highlightedCitation && highlightedCitation.runId === run.id)
  );
  const [activeTab, setActiveTab] = useState<ArenaSide>("a");
  const chunkRefs = useRef<Record<string, HTMLLIElement | null>>({});
  const prevRunIdRef = useRef(run.id);

  useEffect(() => {
    if (prevRunIdRef.current !== run.id) {
      prevRunIdRef.current = run.id;
      setExpanded(Boolean(highlightedCitation && highlightedCitation.runId === run.id));
    }
    if (!highlightedCitation || highlightedCitation.runId !== run.id) {
      return;
    }
    setExpanded(true);
    if (isStrategyMode) {
      setActiveTab(highlightedCitation.side);
    }
  }, [highlightedCitation, isStrategyMode, run.id]);

  useEffect(() => {
    if (!expanded || !highlightedCitation || highlightedCitation.runId !== run.id) {
      return;
    }
    if (isStrategyMode && highlightedCitation.side !== activeTab) {
      return;
    }
    const targetIndex = highlightedCitation.citationIndex;
    const rafId = window.requestAnimationFrame(() => {
      const node = chunkRefs.current[String(targetIndex)];
      node?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [activeTab, expanded, highlightedCitation, isStrategyMode, run.id]);

  const activeSnapshot =
    isStrategyMode && activeTab === "b" && run.retrieval_b ? run.retrieval_b : run.retrieval_a;
  const chunks: RetrievedChunk[] = activeSnapshot.chunks;
  const nearMissChunks: RetrievedChunk[] = activeSnapshot.near_miss_chunks ?? [];

  const activeHighlightIndex =
    highlightedCitation &&
    highlightedCitation.runId === run.id &&
    (!isStrategyMode || highlightedCitation.side === activeTab)
      ? highlightedCitation.citationIndex
      : null;

  return (
    <div className="rounded-xl bg-[var(--bg-surface)] p-3.5">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
          className="flex flex-1 items-center gap-1.5 text-left text-[13px] font-medium text-[var(--text-secondary)] transition hover:text-[var(--text-primary)]"
        >
          <Layers className="h-3.5 w-3.5 shrink-0 text-[var(--side-a)]" />
          <span>
            Retrieved Chunks (<span className="font-mono tabular-nums">{chunks.length}</span>)
          </span>
          <ChevronDown
            className={`ml-auto h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-200 ${
              expanded ? "rotate-180" : ""
            }`}
          />
        </button>

        {expanded && isStrategyMode && (
          <div className="inline-flex shrink-0 rounded-lg bg-[var(--bg-surface-elevated)] p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setActiveTab("a")}
              className={`rounded-md px-2 py-0.5 font-medium transition ${
                activeTab === "a"
                  ? "bg-[var(--side-a-soft)] text-[var(--side-a)]"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              Side A
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("b")}
              className={`rounded-md px-2 py-0.5 font-medium transition ${
                activeTab === "b"
                  ? "bg-[var(--side-b-soft)] text-[var(--side-b)]"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              Side B
            </button>
          </div>
        )}
      </div>

      {expanded && (
        <div className="mt-3 border-t border-[var(--border-subtle)] pt-1">
          {chunks.length === 0 ? (
            <p className="py-2 text-xs text-[var(--text-muted)]">
              No chunks were retrieved for this run.
            </p>
          ) : (
            <ul className="divide-y divide-[var(--border-subtle)]">
              {chunks.map((chunk, idx) => {
                const citeNumber = idx + 1;
                const isHighlighted = activeHighlightIndex === citeNumber;
                const rankDelta = chunk.raw_rank - chunk.final_rank;

                return (
                  <li
                    key={`${chunk.chunk_id}-${citeNumber}`}
                    ref={(el) => {
                      chunkRefs.current[String(citeNumber)] = el;
                    }}
                    className={`space-y-2 py-3 first:pt-2 last:pb-1 transition-all duration-300 ${
                      isHighlighted
                        ? "-mx-2 rounded-lg bg-[var(--side-a-soft)] px-2 ring-1 ring-[var(--side-a)]"
                        : ""
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex items-center gap-1.5">
                        <span className="rounded bg-[var(--side-a-soft)] px-1.5 py-0.5 font-mono text-xs font-semibold tabular-nums text-[var(--side-a)]">
                          [{citeNumber}]
                        </span>
                        {chunk.chunk_level === "parent" && (
                          <Tooltip
                            align="left"
                            position="top"
                            content={
                              (chunk.matched_child_count ?? 1) > 1
                                ? `Matched ${chunk.matched_child_count} child snippets inside this parent passage before expanding to the full surrounding context.`
                                : "Matched on a short snippet for accuracy, then expanded to the full surrounding passage so the AI has more context."
                            }
                          >
                            <span className="cursor-help rounded bg-[var(--side-b-soft)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--side-b)] transition-opacity hover:opacity-90">
                              {(chunk.matched_child_count ?? 1) > 1
                                ? `Parent hydrated · ${chunk.matched_child_count} hits`
                                : "Parent hydrated"}
                            </span>
                          </Tooltip>
                        )}
                        {chunk.page_number !== null && (
                          <span className="text-xs text-[var(--text-muted)]">
                            Page <span className="font-mono tabular-nums">{chunk.page_number}</span>
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5">
                        {rankDelta !== 0 && (
                          <Tooltip
                            align="right"
                            position="bottom"
                            content="How this passage moved up or down after smart reranking (initial rank → final rank)."
                          >
                            <span
                              className={`inline-flex cursor-help items-center gap-0.5 rounded px-1.5 py-0.5 font-mono text-[11px] tabular-nums ${
                                rankDelta > 0
                                  ? "bg-[var(--status-success-soft)] text-[var(--status-success)]"
                                  : "bg-[var(--bg-surface-elevated)] text-[var(--text-muted)]"
                              }`}
                            >
                              <ArrowUpRight className="h-3 w-3" />#{chunk.raw_rank}→#{chunk.final_rank}
                            </span>
                          </Tooltip>
                        )}
                        <CopyButton
                          text={chunk.content}
                          label={`Copy chunk [${citeNumber}] text`}
                        />
                      </div>
                    </div>

                    {chunk.section_path && (
                      <div className="truncate text-xs text-[var(--text-muted)]">
                        {chunk.section_path}
                      </div>
                    )}

                    <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
                      <Tooltip
                        align="left"
                        position="top"
                        content="Combined search score blending meaning and keyword matching. Higher is a stronger match."
                      >
                        <span className="cursor-help hover:text-[var(--text-primary)]">
                          RRF{" "}
                          <span className="font-mono tabular-nums">
                            {chunk.rrf_score.toFixed(4)}
                          </span>
                        </span>
                      </Tooltip>
                      {chunk.rerank_score !== null && (
                        <Tooltip
                          align="center"
                          position="top"
                          content="Relevance score from smart reranking — estimates how well this passage answers your question."
                        >
                          <span className="cursor-help text-[var(--status-warning)] hover:opacity-85">
                            · Rerank{" "}
                            <span className="font-mono tabular-nums">
                              {chunk.rerank_score.toFixed(3)}
                            </span>
                          </span>
                        </Tooltip>
                      )}
                      {chunk.dense_score !== null && (
                        <Tooltip
                          align="right"
                          position="top"
                          content="Meaning similarity (0–1) — how closely this passage's topic matches your question, even with different wording."
                        >
                          <span className="cursor-help hover:text-[var(--text-primary)]">
                            · Dense{" "}
                            <span className="font-mono tabular-nums">
                              {chunk.dense_score.toFixed(3)}
                            </span>
                          </span>
                        </Tooltip>
                      )}
                    </div>

                    {chunk.matched_excerpt && (
                      <div className="rounded-r-md border-l-2 border-[var(--side-b)] bg-[var(--side-b-soft)] px-2.5 py-1.5 text-xs text-[var(--text-secondary)]">
                        <Tooltip
                          align="left"
                          position="top"
                          content="The exact smaller snippet that triggered this match before expanding to the full passage below."
                        >
                          <span className="cursor-help font-medium text-[var(--side-b)] hover:opacity-85">
                            Matched child:
                          </span>
                        </Tooltip>{" "}
                        {chunk.matched_excerpt}
                      </div>
                    )}

                    {chunk.metadata_json?.is_figure && chunk.metadata_json.figure_id && (
                      <FigurePreview
                        documentId={run.document_id}
                        figureId={chunk.metadata_json.figure_id}
                        caption={chunk.metadata_json.nearby_caption}
                        visionDescribed={Boolean(chunk.metadata_json.vision_described)}
                      />
                    )}

                    <p className="max-h-40 overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-[var(--text-secondary)]">
                      {chunk.content}
                    </p>
                  </li>
                );
              })}
            </ul>
          )}

          {nearMissChunks.length > 0 && (
            <div className="mt-4 space-y-2">
              <div className="flex min-w-0 items-center gap-2 text-[10px] font-medium uppercase tracking-wide text-[var(--text-muted)]">
                <span className="h-px flex-1 border-t border-dashed border-[var(--border-strong)]" />
                <Tooltip
                  align="center"
                  position="top"
                  className="min-w-0 shrink"
                  content="Runner-up passages ranked right below the Top-K cutoff. These were excluded from the LLM prompt and citation audit."
                >
                  <span className="block cursor-help text-center leading-snug hover:text-[var(--text-secondary)]">
                    Top-K Cutoff (excluded from LLM prompt)
                  </span>
                </Tooltip>
                <span className="h-px flex-1 border-t border-dashed border-[var(--border-strong)]" />
              </div>

              <ul className="divide-y divide-[var(--border-subtle)]">
                {nearMissChunks.map((chunk, idx) => {
                  const missRank = chunks.length + idx + 1;
                  const rankDelta = chunk.raw_rank - chunk.final_rank;

                  return (
                    <li
                      key={`near-miss-${chunk.chunk_id}-${missRank}`}
                      className="space-y-2 py-2.5 opacity-75 transition-opacity hover:opacity-100"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-xs font-semibold tabular-nums text-[var(--text-muted)]">
                            #{missRank}
                          </span>
                          {chunk.chunk_level === "parent" && (
                            <span className="rounded bg-[var(--side-b-soft)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--side-b)] opacity-85">
                              Parent hydrated
                            </span>
                          )}
                          {chunk.page_number !== null && (
                            <span className="text-xs text-[var(--text-muted)]">
                              Page <span className="font-mono tabular-nums">{chunk.page_number}</span>
                            </span>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5">
                          {rankDelta !== 0 && (
                            <span className="inline-flex items-center gap-0.5 rounded bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
                              <ArrowUpRight className="h-3 w-3" />#{chunk.raw_rank}→#{chunk.final_rank}
                            </span>
                          )}
                          <CopyButton
                            text={chunk.content}
                            label={`Copy near-miss chunk #${missRank} text`}
                          />
                        </div>
                      </div>

                      {chunk.section_path && (
                        <div className="truncate text-xs text-[var(--text-muted)]">
                          {chunk.section_path}
                        </div>
                      )}

                      <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
                        <span>
                          RRF{" "}
                          <span className="font-mono tabular-nums">
                            {chunk.rrf_score.toFixed(4)}
                          </span>
                        </span>
                        {chunk.rerank_score !== null && (
                          <span className="text-[var(--status-warning)] opacity-85">
                            · Rerank{" "}
                            <span className="font-mono tabular-nums">
                              {chunk.rerank_score.toFixed(3)}
                            </span>
                          </span>
                        )}
                        {chunk.dense_score !== null && (
                          <span>
                            · Dense{" "}
                            <span className="font-mono tabular-nums">
                              {chunk.dense_score.toFixed(3)}
                            </span>
                          </span>
                        )}
                      </div>

                      {chunk.matched_excerpt && (
                        <div className="rounded-r-md border-l-2 border-[var(--side-b)] bg-[var(--side-b-soft)] px-2.5 py-1.5 text-xs text-[var(--text-secondary)] opacity-90">
                          <span className="font-medium text-[var(--side-b)]">Matched child:</span>{" "}
                          {chunk.matched_excerpt}
                        </div>
                      )}

                      {chunk.metadata_json?.is_figure && chunk.metadata_json.figure_id && (
                        <FigurePreview
                          documentId={run.document_id}
                          figureId={chunk.metadata_json.figure_id}
                          caption={chunk.metadata_json.nearby_caption}
                          visionDescribed={Boolean(chunk.metadata_json.vision_described)}
                          compact
                        />
                      )}

                      <p className="max-h-32 overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-[var(--text-muted)]">
                        {chunk.content}
                      </p>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
