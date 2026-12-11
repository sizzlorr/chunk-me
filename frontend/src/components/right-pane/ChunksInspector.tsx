import { ArrowUpRight, ChevronDown, Layers } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ActiveCitationPreview, ArenaRunRead, ArenaSide, RetrievedChunk } from "../../api/types";
import { CopyButton } from "../ui/CopyButton";
import { Tooltip } from "../ui/Tooltip";

interface ChunksInspectorProps {
  run: ArenaRunRead;
  highlightedCitation: ActiveCitationPreview | null;
}

export function ChunksInspector({ run, highlightedCitation }: ChunksInspectorProps) {
  const isStrategyMode = run.mode === "strategy_comparison" && run.retrieval_b !== null;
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

  const activeHighlightIndex =
    highlightedCitation &&
    highlightedCitation.runId === run.id &&
    (!isStrategyMode || highlightedCitation.side === activeTab)
      ? highlightedCitation.citationIndex
      : null;

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
          className="flex flex-1 items-center gap-1.5 text-left text-xs font-semibold uppercase tracking-wider text-slate-300 transition hover:text-white"
        >
          <Layers className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
          <span>Retrieved Chunks ({chunks.length})</span>
          <ChevronDown
            className={`ml-auto h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform duration-200 ${
              expanded ? "rotate-180" : ""
            }`}
          />
        </button>

        {expanded && isStrategyMode && (
          <div className="inline-flex shrink-0 rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setActiveTab("a")}
              className={`rounded-md px-2 py-0.5 font-medium transition ${
                activeTab === "a" ? "bg-cyan-500/20 text-cyan-200" : "text-slate-400"
              }`}
            >
              Side A
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("b")}
              className={`rounded-md px-2 py-0.5 font-medium transition ${
                activeTab === "b" ? "bg-indigo-500/20 text-indigo-200" : "text-slate-400"
              }`}
            >
              Side B
            </button>
          </div>
        )}
      </div>

      {expanded && (
        <div className="mt-3">
          {chunks.length === 0 ? (
            <p className="text-xs text-slate-500">No chunks were retrieved for this run.</p>
          ) : (
            <ul className="space-y-2.5">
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
                    className={`space-y-2 rounded-lg border p-2.5 transition-all duration-300 ${
                      isHighlighted
                        ? "border-cyan-400 bg-cyan-950/35 ring-2 ring-cyan-400/50"
                        : "border-slate-800/90 bg-slate-950/60"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex items-center gap-1.5">
                        <span className="rounded border border-cyan-500/40 bg-cyan-500/15 px-1.5 py-0.5 font-mono text-xs font-semibold text-cyan-200">
                          [{citeNumber}]
                        </span>
                        {chunk.chunk_level === "parent" && (
                          <Tooltip
                            align="left"
                            position="top"
                            content="Parent-Child Hydration — retrieved via a smaller child chunk for precise matching, then expanded to its full parent passage for richer LLM context."
                          >
                            <span className="cursor-help rounded bg-indigo-500/15 px-1.5 py-0.5 text-[11px] font-medium text-indigo-300 transition-colors hover:bg-indigo-500/25">
                              Parent hydrated
                            </span>
                          </Tooltip>
                        )}
                        {chunk.page_number !== null && (
                          <span className="font-mono text-xs text-slate-400">
                            Page {chunk.page_number}
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5">
                        {rankDelta !== 0 && (
                          <Tooltip
                            align="right"
                            position="bottom"
                            content="Rank shift from raw Hybrid RRF order to final FlashRank Cross-Encoder order."
                          >
                            <span
                              className={`inline-flex cursor-help items-center gap-0.5 rounded px-1.5 py-0.5 font-mono text-[11px] ${
                                rankDelta > 0
                                  ? "bg-emerald-500/15 text-emerald-300"
                                  : "bg-slate-800 text-slate-400"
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
                      <div className="truncate font-mono text-[11px] text-slate-400">
                        {chunk.section_path}
                      </div>
                    )}

                    <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
                      <Tooltip
                        align="left"
                        position="top"
                        content="Reciprocal Rank Fusion score combining dense vector similarity and sparse BM25 full-text search."
                      >
                        <span className="cursor-help hover:text-slate-200">
                          RRF {chunk.rrf_score.toFixed(4)}
                        </span>
                      </Tooltip>
                      {chunk.rerank_score !== null && (
                        <Tooltip
                          align="center"
                          position="top"
                          content="FlashRank MiniLM cross-encoder relevance score."
                        >
                          <span className="cursor-help text-amber-300 hover:text-amber-200">
                            · Rerank {chunk.rerank_score.toFixed(3)}
                          </span>
                        </Tooltip>
                      )}
                      {chunk.dense_score !== null && (
                        <Tooltip
                          align="right"
                          position="top"
                          content="Dense Cosine Similarity (0–1) — semantic closeness between the query embedding and this chunk's 768-dim pgvector embedding."
                        >
                          <span className="cursor-help hover:text-slate-200">
                            · Dense {chunk.dense_score.toFixed(3)}
                          </span>
                        </Tooltip>
                      )}
                    </div>

                    {chunk.matched_excerpt && (
                      <div className="rounded border border-indigo-500/20 bg-indigo-950/20 px-2 py-1.5 text-xs text-indigo-200/90">
                        <Tooltip
                          align="left"
                          position="top"
                          content="The specific smaller child chunk snippet that matched your query before its parent passage was hydrated."
                        >
                          <span className="cursor-help font-semibold text-indigo-300 hover:text-indigo-200">
                            Matched child:
                          </span>
                        </Tooltip>{" "}
                        {chunk.matched_excerpt}
                      </div>
                    )}

                    <p className="max-h-40 overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-slate-300">
                      {chunk.content}
                    </p>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
