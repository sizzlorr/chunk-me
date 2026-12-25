import {
  AlertTriangle,
  Award,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  ExternalLink,
  FileJson2,
  Loader2,
  MoreVertical,
  RotateCw,
  SlidersHorizontal,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type {
  ActiveCitationPreview,
  ArenaRunRead,
  ArenaSide,
  ModelCatalogItem,
  RetrievedChunk,
} from "../../api/types";
import { describeRunInstructionsBadge, omitRedundantDocRulePills } from "../../utils/docInstructions";
import { formatStrategyType } from "../../utils/format";
import { describeActiveCustomizations, formatRetrievalTooltip } from "../../utils/pipelineConfig";
import { sanitizeExternalHttpUrl } from "../../utils/safeMarkdown";
import { CopyButton, copyText } from "../ui/CopyButton";
import { Tooltip } from "../ui/Tooltip";
import { ExportEvalModal } from "./ExportEvalModal";
import { resolveModelDisplay } from "./ModelSelect";
import { StreamColumn } from "./StreamColumn";

export interface RetryModelOverride {
  id: string;
  label: string;
}

interface ArenaRunCardProps {
  run: ArenaRunRead;
  documentFilename?: string;
  models?: ModelCatalogItem[];
  indexNameById?: ReadonlyMap<string, string>;
  runNumber?: number;
  batchPositionLabel?: string;
  streaming: boolean;
  evaluating?: boolean;
  selected?: boolean;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
  retryingSide?: ArenaSide | null;
  retryDisabled?: boolean;
  rerunDisabled?: boolean;
  deleting?: boolean;
  deleteDisabled?: boolean;
  fallbackModelA?: RetryModelOverride | null;
  fallbackModelB?: RetryModelOverride | null;
  onSelectRun?: () => void;
  onOpenTelemetry?: () => void;
  onRerun?: () => void;
  onInspectConfig?: () => void;
  onDelete?: () => void;
  onRetrySide?: (runId: string, side: ArenaSide, overrideModel?: string) => void;
  onSelectCitation?: (preview: ActiveCitationPreview) => void;
}

export function ArenaRunCard({
  run,
  documentFilename = "document.md",
  models = [],
  indexNameById,
  runNumber,
  batchPositionLabel,
  streaming,
  evaluating = false,
  selected = false,
  collapsed = false,
  onToggleCollapse,
  retryingSide = null,
  retryDisabled = false,
  rerunDisabled = false,
  deleting = false,
  deleteDisabled = false,
  fallbackModelA = null,
  fallbackModelB = null,
  onSelectRun,
  onRerun,
  onInspectConfig,
  onDelete,
  onRetrySide,
  onSelectCitation,
}: ArenaRunCardProps) {
  const [exportOpen, setExportOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [copiedTrace, setCopiedTrace] = useState(false);
  const copyTraceTimerRef = useRef<number | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [selectedCite, setSelectedCite] = useState<{
    side: ArenaSide;
    num: number;
    chunk: RetrievedChunk | null;
  } | null>(null);

  useEffect(() => {
    return () => {
      if (copyTraceTimerRef.current !== null) {
        window.clearTimeout(copyTraceTimerRef.current);
      }
    };
  }, []);

  async function handleCopyTraceId() {
    if (!run.langfuse_trace_id) {
      return;
    }
    const ok = await copyText(run.langfuse_trace_id);
    if (!ok) {
      return;
    }
    setCopiedTrace(true);
    if (copyTraceTimerRef.current !== null) {
      window.clearTimeout(copyTraceTimerRef.current);
    }
    copyTraceTimerRef.current = window.setTimeout(() => {
      setCopiedTrace(false);
      copyTraceTimerRef.current = null;
    }, 1500);
  }

  useEffect(() => {
    if (!menuOpen) {
      return;
    }

    function handleMouseDown(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMenuOpen(false);
      }
    }

    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [menuOpen]);

  function handleCitationClick(side: ArenaSide, citationNumber: number) {
    const snapshot = side === "b" && run.retrieval_b ? run.retrieval_b : run.retrieval_a;
    const chunk = snapshot.chunks[citationNumber - 1] ?? null;
    setSelectedCite({ side, num: citationNumber, chunk });
    onSelectRun?.();
    onSelectCitation?.({ runId: run.id, side, citationIndex: citationNumber, chunk });
  }

  const snapshotB = run.retrieval_b ?? run.retrieval_a;
  const strategyA =
    indexNameById?.get(run.index_a_id) ??
    formatStrategyType(run.retrieval_a.telemetry.strategy || "index-a");
  const strategyB =
    (run.index_b_id ? indexNameById?.get(run.index_b_id) : undefined) ??
    (run.retrieval_b
      ? formatStrategyType(run.retrieval_b.telemetry.strategy || "index-b")
      : strategyA);
  const displayA = resolveModelDisplay(run.model_a, models);
  const displayB = resolveModelDisplay(run.model_b, models);
  const docRulesBadge = describeRunInstructionsBadge(run.config_a, run.config_b);
  const runDiffPills = omitRedundantDocRulePills(
    describeActiveCustomizations(run.config_a, run.config_b),
    Boolean(docRulesBadge)
  );
  const safeTraceUrl = sanitizeExternalHttpUrl(run.langfuse_trace_url);
  const isCollapsed = Boolean(collapsed && !streaming && onToggleCollapse);
  const hasError = Boolean(run.metrics_a.error || run.metrics_b.error);
  const modeLabel =
    run.mode === "model_comparison"
      ? "Model A vs B"
      : run.mode === "strategy_comparison"
        ? "Strategy A vs B"
        : "Pipeline Ablation";
  const timeLabel = new Date(run.created_at).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
  const comparisonSummary =
    run.mode === "model_comparison"
      ? `${displayA.label} vs ${displayB.label}`
      : strategyA !== strategyB
        ? `${strategyA} vs ${strategyB}`
        : `${displayA.label} · ${strategyA}`;
  const metaLine = isCollapsed
    ? `${modeLabel} · ${comparisonSummary} · ${timeLabel}`
    : `${modeLabel} · ${timeLabel}`;
  const badgeLabel = batchPositionLabel ?? (runNumber !== undefined ? `#${runNumber}` : null);
  const isNestedInBatch = Boolean(batchPositionLabel);

  return (
    <article
      onClick={() => {
        onSelectRun?.();
        if (isCollapsed) {
          onToggleCollapse?.();
        }
      }}
      className={`transition ${
        isNestedInBatch
          ? "rounded-2xl bg-[var(--bg-surface)]"
          : "rounded-[20px] bg-[var(--bg-pane)] shadow-[var(--shadow-pane)]"
      } ${
        isCollapsed
          ? `cursor-pointer px-4 py-2.5 ${
              isNestedInBatch ? "hover:bg-[var(--bg-surface-elevated)]" : "hover:bg-[var(--bg-surface)]"
            }`
          : "space-y-3 p-4"
      } ${selected ? "ring-1 ring-[var(--accent-primary)]" : ""}`}
    >
      <div className="flex flex-col gap-2 md:flex-row md:items-start md:justify-between md:gap-4">
        {onToggleCollapse && !streaming ? (
          <button
            type="button"
            aria-expanded={!isCollapsed}
            aria-label={isCollapsed ? "Expand Arena run" : "Collapse Arena run"}
            onClick={(event) => {
              event.stopPropagation();
              onSelectRun?.();
              onToggleCollapse();
            }}
            className="group flex min-w-0 flex-1 cursor-pointer items-start gap-2 text-left"
          >
            {isCollapsed ? (
              <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-[var(--text-muted)] transition group-hover:text-[var(--text-primary)]" />
            ) : (
              <ChevronDown className="mt-0.5 h-4 w-4 shrink-0 text-[var(--text-muted)] transition group-hover:text-[var(--text-primary)]" />
            )}
            <div className="min-w-0 flex-1">
              <div className="flex min-w-0 items-baseline gap-2">
                {badgeLabel && (
                  <span className="shrink-0 rounded bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums text-[var(--text-muted)]">
                    {badgeLabel}
                  </span>
                )}
                <p
                  title={isCollapsed ? run.query : undefined}
                  className={
                    isCollapsed
                      ? "line-clamp-1 min-w-0 text-sm font-medium text-[var(--text-primary)]"
                      : "min-w-0 text-[15px] font-semibold leading-snug text-[var(--text-primary)]"
                  }
                >
                  {run.query}
                </p>
              </div>
              <p className="mt-0.5 truncate font-sans text-xs text-[var(--text-muted)]">
                {metaLine}
              </p>
            </div>
          </button>
        ) : (
          <div className="min-w-0 flex-1">
            <div className="flex min-w-0 items-baseline gap-2">
              {badgeLabel && (
                <span className="shrink-0 rounded bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums text-[var(--text-muted)]">
                  {badgeLabel}
                </span>
              )}
              <p className="min-w-0 text-[15px] font-semibold leading-snug text-[var(--text-primary)]">
                {run.query}
              </p>
            </div>
            <p className="mt-0.5 truncate font-sans text-xs text-[var(--text-muted)]">
              {metaLine}
            </p>
          </div>
        )}
        <div
          onClick={(event) => {
            if (isCollapsed) {
              event.stopPropagation();
            }
          }}
          className="flex shrink-0 items-center justify-end gap-1.5 text-xs"
        >
          {isCollapsed && hasError && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[var(--status-danger-soft)] px-2 py-0.5 font-medium text-[var(--status-danger)]">
              <AlertTriangle className="h-3 w-3" />
              <span>Error</span>
            </span>
          )}
          {evaluating && !run.eval_result ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-[var(--accent-soft)] px-2.5 py-0.5 font-medium text-[var(--accent-primary)]">
              <Loader2 className="h-3 w-3 animate-spin" />
              <span>Judging...</span>
            </span>
          ) : run.eval_result ? (
            <Tooltip align="right" position="bottom" content={run.eval_result.reasoning}>
              <span
                className={`inline-flex cursor-help items-center gap-1.5 rounded-full px-2.5 py-0.5 font-medium ${
                  run.eval_result.winner === "a"
                    ? "bg-[var(--side-a-soft)] text-[var(--side-a)]"
                    : run.eval_result.winner === "b"
                      ? "bg-[var(--side-b-soft)] text-[var(--side-b)]"
                      : "bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)]"
                }`}
              >
                {run.eval_result.winner === "tie" ? (
                  <Award className="h-3 w-3" />
                ) : (
                  <span
                    aria-hidden="true"
                    className={`h-2 w-2 rounded-full ${
                      run.eval_result.winner === "a"
                        ? "bg-[var(--side-a)]"
                        : "bg-[var(--side-b)]"
                    }`}
                  />
                )}
                <span>
                  {run.eval_result.winner === "a"
                    ? "A"
                    : run.eval_result.winner === "b"
                      ? "B"
                      : "Tie"}
                </span>
              </span>
            </Tooltip>
          ) : null}

          {!streaming && (
            <div ref={menuRef} className="relative">
              <button
                type="button"
                aria-label="Run actions"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                title="Run actions"
                onClick={(event) => {
                  event.stopPropagation();
                  setMenuOpen((prev) => !prev);
                }}
                className={`inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-lg transition ${
                  menuOpen
                    ? "bg-[var(--bg-hover)] text-[var(--text-primary)]"
                    : "text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                }`}
              >
                <MoreVertical className="h-3.5 w-3.5" />
              </button>

              {menuOpen && (
                <div
                  role="menu"
                  aria-label="Run actions"
                  onClick={(event) => event.stopPropagation()}
                  className="absolute right-0 top-full z-40 mt-1.5 w-48 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] p-1 shadow-[var(--shadow-floating)]"
                >
                  {onRerun && (
                    <button
                      type="button"
                      role="menuitem"
                      disabled={rerunDisabled}
                      onClick={(event) => {
                        event.stopPropagation();
                        setMenuOpen(false);
                        onRerun();
                      }}
                      className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-[var(--text-primary)] transition hover:bg-[var(--bg-hover)] disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <RotateCw className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                      <span>Rerun</span>
                    </button>
                  )}
                  {onInspectConfig && (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={(event) => {
                        event.stopPropagation();
                        setMenuOpen(false);
                        onInspectConfig();
                      }}
                      className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-[var(--text-primary)] transition hover:bg-[var(--bg-hover)]"
                    >
                      <SlidersHorizontal className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                      <span>View Config</span>
                    </button>
                  )}
                  <button
                    type="button"
                    role="menuitem"
                    onClick={(event) => {
                      event.stopPropagation();
                      setMenuOpen(false);
                      setExportOpen(true);
                    }}
                    className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-[var(--text-primary)] transition hover:bg-[var(--bg-hover)]"
                  >
                    <FileJson2 className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                    <span>Export Eval Case</span>
                  </button>
                  {run.langfuse_trace_id && (
                    <>
                      <div className="my-1 border-t border-[var(--border-subtle)]" />
                      <button
                        type="button"
                        role="menuitem"
                        title={run.langfuse_trace_id}
                        onClick={(event) => {
                          event.stopPropagation();
                          void handleCopyTraceId();
                        }}
                        className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-[var(--text-primary)] transition hover:bg-[var(--bg-hover)]"
                      >
                        {copiedTrace ? (
                          <>
                            <Check className="h-3.5 w-3.5 text-[var(--status-success)]" />
                            <span className="text-[var(--status-success)]">Copied trace ID</span>
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                            <span>Copy trace ID</span>
                          </>
                        )}
                      </button>
                      {safeTraceUrl && (
                        <a
                          role="menuitem"
                          href={safeTraceUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(event) => {
                            event.stopPropagation();
                            setMenuOpen(false);
                          }}
                          className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-[var(--text-primary)] transition hover:bg-[var(--bg-hover)]"
                        >
                          <ExternalLink className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                          <span>Open in Langfuse</span>
                        </a>
                      )}
                    </>
                  )}
                  {onDelete && (
                    <>
                      <div className="my-1 border-t border-[var(--border-subtle)]" />
                      <button
                        type="button"
                        role="menuitem"
                        disabled={deleting || deleteDisabled}
                        onClick={(event) => {
                          event.stopPropagation();
                          setMenuOpen(false);
                          onDelete();
                        }}
                        className="flex w-full cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-[var(--status-danger)] transition hover:bg-[var(--status-danger-soft)] disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        <span>{deleting ? "Removing..." : "Remove card"}</span>
                      </button>
                    </>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {!isCollapsed && (
        <>
          {(docRulesBadge || runDiffPills.length > 0) && (
            <div className="flex flex-wrap items-center gap-1.5">
              {docRulesBadge && (
                <Tooltip align="left" position="top" content={docRulesBadge.tooltip}>
                  <span className="cursor-help rounded-full bg-[var(--status-warning-soft)] px-2 py-0.5 font-sans text-[11px] font-medium text-[var(--status-warning)]">
                    {docRulesBadge.label}
                  </span>
                </Tooltip>
              )}
              {runDiffPills.map((pill) => (
                <span
                  key={pill}
                  className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-sans text-[11px] text-[var(--text-secondary)]"
                >
                  {pill}
                </span>
              ))}
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            <StreamColumn
              side="a"
              title={displayA.label}
              modelId={run.model_a}
              provider={displayA.provider}
              subtitle={`Strategy: ${strategyA} · ${run.retrieval_a.chunks.length} chunks`}
              retrievalTooltip={formatRetrievalTooltip(run.retrieval_a)}
              content={run.response_a}
              metrics={run.metrics_a}
              rerankCostUsd={run.retrieval_a.telemetry.rerank_cost_usd}
              rerankInputTokens={run.retrieval_a.telemetry.rerank_input_tokens}
              rerankOutputTokens={run.retrieval_a.telemetry.rerank_output_tokens}
              sharedRetrieval={run.retrieval_b === null}
              citationCheck={run.eval_result?.side_a.citation_check ?? null}
              maxCitationIndex={run.retrieval_a.chunks.length}
              streaming={streaming}
              retrying={retryingSide === "a"}
              retryDisabled={retryDisabled}
              retryModelLabel={fallbackModelA?.label ?? null}
              onRetry={
                onRetrySide ? () => onRetrySide(run.id, "a", fallbackModelA?.id) : undefined
              }
              onCitationClick={(num) => handleCitationClick("a", num)}
            />
            <StreamColumn
              side="b"
              title={displayB.label}
              modelId={run.model_b}
              provider={displayB.provider}
              subtitle={`Strategy: ${strategyB} · ${snapshotB.chunks.length} chunks`}
              retrievalTooltip={formatRetrievalTooltip(snapshotB)}
              content={run.response_b}
              metrics={run.metrics_b}
              rerankCostUsd={snapshotB.telemetry.rerank_cost_usd}
              rerankInputTokens={snapshotB.telemetry.rerank_input_tokens}
              rerankOutputTokens={snapshotB.telemetry.rerank_output_tokens}
              sharedRetrieval={run.retrieval_b === null}
              citationCheck={run.eval_result?.side_b.citation_check ?? null}
              maxCitationIndex={snapshotB.chunks.length}
              streaming={streaming}
              retrying={retryingSide === "b"}
              retryDisabled={retryDisabled}
              retryModelLabel={fallbackModelB?.label ?? null}
              onRetry={
                onRetrySide ? () => onRetrySide(run.id, "b", fallbackModelB?.id) : undefined
              }
              onCitationClick={(num) => handleCitationClick("b", num)}
            />
          </div>

          {selectedCite && (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] p-3.5 text-sm">
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5 font-semibold text-[var(--text-primary)]">
                  <BookOpen className="h-4 w-4 text-[var(--accent-primary)]" />
                  <span>
                    Citation [{selectedCite.num}] (Side {selectedCite.side.toUpperCase()})
                  </span>
                  {selectedCite.chunk && (
                    <span className="font-sans text-xs font-normal text-[var(--text-muted)]">
                      {selectedCite.chunk.page_number !== null
                        ? `Page ${selectedCite.chunk.page_number}`
                        : "No page"}
                      {selectedCite.chunk.section_path
                        ? ` · ${selectedCite.chunk.section_path}`
                        : ""}
                    </span>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  {selectedCite.chunk && (
                    <CopyButton
                      text={selectedCite.chunk.content}
                      label={`Copy citation [${selectedCite.num}] text`}
                    />
                  )}
                  <button
                    type="button"
                    onClick={(event) => {
                      event.stopPropagation();
                      setSelectedCite(null);
                    }}
                    aria-label="Close citation preview"
                    className="cursor-pointer rounded p-1 text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              </div>
              {selectedCite.chunk ? (
                <p className="max-h-48 overflow-y-auto whitespace-pre-wrap text-sm leading-relaxed text-[var(--text-secondary)]">
                  {selectedCite.chunk.content}
                </p>
              ) : (
                <p className="text-xs text-[var(--status-danger)]">
                  Out-of-range citation [{selectedCite.num}] — no matching chunk was retrieved.
                </p>
              )}
            </div>
          )}
        </>
      )}

      {exportOpen && (
        <ExportEvalModal
          run={run}
          documentFilename={documentFilename}
          onClose={() => setExportOpen(false)}
        />
      )}
    </article>
  );
}
