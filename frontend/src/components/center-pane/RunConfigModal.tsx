import { AlertTriangle, Check, SlidersHorizontal, X } from "lucide-react";
import { useEffect, useMemo } from "react";
import { createPortal } from "react-dom";
import type {
  ArenaRunRead,
  ChunkingConfig,
  IndexJobStatus,
  ModelCatalogItem,
  SidePipelineConfig,
} from "../../api/types";
import { formatStrategyType, getIndexDisplayName } from "../../utils/format";
import {
  createSideConfig,
  formatChunkingAdvancedTags,
  formatRerankerModelShort,
  formatRetrievalModeShort,
} from "../../utils/pipelineConfig";
import { CopyButton } from "../ui/CopyButton";
import { resolveModelDisplay } from "./ModelSelect";

interface RunConfigModalProps {
  run: ArenaRunRead;
  indexes: IndexJobStatus[];
  readyIndexes: IndexJobStatus[];
  models: ModelCatalogItem[];
  applyDisabled?: boolean;
  onApplyConfig: (run: ArenaRunRead) => void;
  onClose: () => void;
}

interface ConfigRow {
  label: string;
  valueA: string;
  valueB: string;
}

function summarizeChunkingParams(config: ChunkingConfig): string {
  switch (config.strategy) {
    case "recursive":
      return `size=${config.chunk_size}, overlap=${config.chunk_overlap}`;
    case "parent_child": {
      const pOverlap = config.parent_overlap ? `, p_overlap=${config.parent_overlap}` : "";
      return `parent=${config.parent_chunk_size}${pOverlap}, child=${config.child_chunk_size}, c_overlap=${config.child_overlap}`;
    }
    case "semantic": {
      const maxCap = config.max_chunk_size ? `, max=${config.max_chunk_size}` : "";
      return `threshold=${config.breakpoint_threshold}, min=${config.min_chunk_size}${maxCap}`;
    }
    case "markdown":
      return `${config.headers_to_split_on.join(" ")} · max=${config.max_chunk_size}`;
  }
}

function formatIndexSummary(
  index: IndexJobStatus | undefined,
  fallbackStrategy: string | undefined
): string {
  if (!index) {
    return fallbackStrategy
      ? `${formatStrategyType(fallbackStrategy)} (deleted)`
      : "Deleted strategy";
  }
  const name = getIndexDisplayName(index);
  const type = formatStrategyType(index.strategy);
  return name === type ? type : `${name} (${type})`;
}

function formatBool(val: boolean | null | undefined): string {
  return val ? "On" : "Off";
}

function formatNullable(val: number | string | null | undefined, fallback = "Default"): string {
  return val === null || val === undefined || val === "" ? fallback : String(val);
}

function formatRerankerSummary(cfg: SidePipelineConfig): string {
  if (!cfg.use_reranker) {
    return "Off";
  }
  return formatRerankerModelShort(cfg.reranker_model, cfg.llm_reranker_model);
}

function formatPreprocessingSummary(index: IndexJobStatus | undefined): string {
  if (!index) {
    return "—";
  }
  const flags = [
    ...formatChunkingAdvancedTags(index.config),
    ...(index.config.contextual_prefix ? ["+prefix"] : []),
  ];
  return flags.length > 0 ? flags.join(", ") : "Clean baseline";
}

function SectionTable({
  title,
  rows,
}: {
  title: string;
  rows: ConfigRow[];
}) {
  return (
    <div className="space-y-1.5">
      <h4 className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
        {title}
      </h4>
      <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="divide-y divide-[var(--border-subtle)]">
          {rows.map((row) => {
            const differs = row.valueA !== row.valueB;
            return (
              <div
                key={row.label}
                className={`grid grid-cols-[minmax(120px,1.1fr)_minmax(0,1.4fr)_minmax(0,1.4fr)] items-start gap-3 px-3 py-1.5 text-xs ${
                  differs ? "bg-[var(--status-warning-soft)]" : ""
                }`}
              >
                <span className="flex items-center gap-1.5 text-[var(--text-secondary)]">
                  <span>{row.label}</span>
                  {differs && (
                    <span className="rounded-full bg-[var(--bg-pane)] px-1.5 py-0.5 font-sans text-[9px] font-semibold uppercase text-[var(--status-warning)]">
                      diff
                    </span>
                  )}
                </span>
                <span className="break-words font-mono text-[11px] text-[var(--side-a)]">
                  {row.valueA}
                </span>
                <span className="break-words font-mono text-[11px] text-[var(--side-b)]">
                  {row.valueB}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function RunConfigModal({
  run,
  indexes,
  readyIndexes,
  models,
  applyDisabled = false,
  onApplyConfig,
  onClose,
}: RunConfigModalProps) {
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown, true);
    return () => window.removeEventListener("keydown", handleKeyDown, true);
  }, [onClose]);

  const indexA = indexes.find((idx) => idx.id === run.index_a_id);
  const indexB = indexes.find((idx) => idx.id === (run.index_b_id ?? run.index_a_id));
  const effectiveA = useMemo(() => createSideConfig(run.config_a ?? undefined), [run.config_a]);
  const effectiveB = useMemo(
    () =>
      createSideConfig(
        (run.mode === "ablation" ? run.config_b : run.config_a) ?? run.config_a ?? undefined
      ),
    [run.config_a, run.config_b, run.mode]
  );

  const displayA = resolveModelDisplay(run.model_a, models);
  const displayB = resolveModelDisplay(run.model_b, models);
  const judgeModel = run.eval_result?.judge_model ?? null;

  const missingIndexA = !readyIndexes.some((idx) => idx.id === run.index_a_id);
  const missingIndexB =
    run.mode === "strategy_comparison" &&
    Boolean(run.index_b_id && !readyIndexes.some((idx) => idx.id === run.index_b_id));
  const unavailableModelA =
    models.length > 0 && !models.some((m) => m.id === run.model_a && m.available);
  const unavailableModelB =
    run.mode === "model_comparison" &&
    models.length > 0 &&
    !models.some((m) => m.id === run.model_b && m.available);
  const warnings: string[] = [];
  if (missingIndexA || missingIndexB) {
    warnings.push(
      "One or more indexed strategies from this run are missing or not ready; applying will fall back to an available ready strategy."
    );
  }
  if (unavailableModelA || unavailableModelB) {
    warnings.push(
      "One or more models from this run are currently unavailable; applying will fall back to the first available model."
    );
  }

  const modeLabel =
    run.mode === "model_comparison"
      ? "Model A vs B"
      : run.mode === "strategy_comparison"
        ? "Strategy A vs B"
        : "Pipeline Ablation";

  const copyPayload = useMemo(
    () =>
      JSON.stringify(
        {
          mode: run.mode,
          model_a: run.model_a,
          model_b: run.model_b,
          judge_model: judgeModel,
          index_a: indexA
            ? { id: indexA.id, name: indexA.name, config: indexA.config }
            : { id: run.index_a_id, deleted: true },
          index_b: indexB
            ? { id: indexB.id, name: indexB.name, config: indexB.config }
            : { id: run.index_b_id ?? run.index_a_id, deleted: true },
          config_a: effectiveA,
          config_b: effectiveB,
        },
        null,
        2
      ),
    [
      effectiveA,
      effectiveB,
      indexA,
      indexB,
      judgeModel,
      run.index_a_id,
      run.index_b_id,
      run.mode,
      run.model_a,
      run.model_b,
    ]
  );

  const modelRows: ConfigRow[] = [
    {
      label: "Model",
      valueA: `${displayA.label} (${run.model_a})`,
      valueB: `${displayB.label} (${run.model_b})`,
    },
    {
      label: "Indexed strategy",
      valueA: formatIndexSummary(indexA, run.retrieval_a.telemetry.strategy),
      valueB: formatIndexSummary(indexB, (run.retrieval_b ?? run.retrieval_a).telemetry.strategy),
    },
    {
      label: "Chunking params",
      valueA: indexA ? summarizeChunkingParams(indexA.config) : "—",
      valueB: indexB ? summarizeChunkingParams(indexB.config) : "—",
    },
    {
      label: "Embedding",
      valueA: indexA ? (indexA.config.embedding_provider ?? "gemini") : "—",
      valueB: indexB ? (indexB.config.embedding_provider ?? "gemini") : "—",
    },
    {
      label: "Preprocessing",
      valueA: formatPreprocessingSummary(indexA),
      valueB: formatPreprocessingSummary(indexB),
    },
    {
      label: "Figures (Vision)",
      valueA: indexA ? formatBool(indexA.config.include_figures) : "—",
      valueB: indexB ? formatBool(indexB.config.include_figures) : "—",
    },
  ];

  const retrievalRows: ConfigRow[] = [
    {
      label: "Retrieval mode",
      valueA: formatRetrievalModeShort(effectiveA.retrieval_mode),
      valueB: formatRetrievalModeShort(effectiveB.retrieval_mode),
    },
    { label: "Top K", valueA: String(effectiveA.top_k), valueB: String(effectiveB.top_k) },
    {
      label: "Max context tokens",
      valueA: formatNullable(effectiveA.max_context_tokens, "Unlimited"),
      valueB: formatNullable(effectiveB.max_context_tokens, "Unlimited"),
    },
    {
      label: "Reranker",
      valueA: formatRerankerSummary(effectiveA),
      valueB: formatRerankerSummary(effectiveB),
    },
    {
      label: "Rerank target",
      valueA: effectiveA.rerank_target,
      valueB: effectiveB.rerank_target,
    },
    {
      label: "Rerank pool size",
      valueA: formatNullable(effectiveA.rerank_pool_size),
      valueB: formatNullable(effectiveB.rerank_pool_size),
    },
    {
      label: "Hydrate parents",
      valueA: formatBool(effectiveA.hydrate_parents),
      valueB: formatBool(effectiveB.hydrate_parents),
    },
    {
      label: "Parent score agg",
      valueA: effectiveA.parent_score_aggregation,
      valueB: effectiveB.parent_score_aggregation,
    },
    { label: "RRF k", valueA: String(effectiveA.rrf_k), valueB: String(effectiveB.rrf_k) },
    {
      label: "Dense / Sparse wt",
      valueA: `${effectiveA.dense_weight} / ${effectiveA.sparse_weight}`,
      valueB: `${effectiveB.dense_weight} / ${effectiveB.sparse_weight}`,
    },
    { label: "FTS mode", valueA: effectiveA.fts_mode, valueB: effectiveB.fts_mode },
    {
      label: "FTS length norm",
      valueA: formatBool(effectiveA.fts_length_norm),
      valueB: formatBool(effectiveB.fts_length_norm),
    },
    {
      label: "Candidate mult",
      valueA: formatNullable(effectiveA.candidate_multiplier),
      valueB: formatNullable(effectiveB.candidate_multiplier),
    },
    {
      label: "Min candidates",
      valueA: formatNullable(effectiveA.min_candidates),
      valueB: formatNullable(effectiveB.min_candidates),
    },
  ];

  const generationRows: ConfigRow[] = [
    {
      label: "Temperature",
      valueA: String(effectiveA.temperature),
      valueB: String(effectiveB.temperature),
    },
    {
      label: "Max tokens",
      valueA: String(effectiveA.max_tokens),
      valueB: String(effectiveB.max_tokens),
    },
    {
      label: "Strict citations",
      valueA: formatBool(effectiveA.strict_citations),
      valueB: formatBool(effectiveB.strict_citations),
    },
    {
      label: "Context order",
      valueA: effectiveA.context_order,
      valueB: effectiveB.context_order,
    },
    {
      label: "Metadata headers",
      valueA: formatBool(effectiveA.include_metadata_headers),
      valueB: formatBool(effectiveB.include_metadata_headers),
    },
    {
      label: "Doc rules enabled",
      valueA: formatBool(effectiveA.use_custom_instructions ?? true),
      valueB: formatBool(effectiveB.use_custom_instructions ?? true),
    },
    {
      label: "Custom instructions",
      valueA:
        effectiveA.use_custom_instructions ?? true
          ? (effectiveA.custom_instructions ?? "").trim() || "None"
          : "Disabled",
      valueB:
        effectiveB.use_custom_instructions ?? true
          ? (effectiveB.custom_instructions ?? "").trim() || "None"
          : "Disabled",
    },
    {
      label: "Judge model",
      valueA: judgeModel ?? "Not run",
      valueB: judgeModel ?? "Not run",
    },
  ];

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Arena run configuration"
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-scrim)] p-4 backdrop-blur-[2px]"
      onClick={onClose}
    >
      <div
        className="flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] shadow-[var(--shadow-floating)]"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-[var(--border-subtle)] px-5 py-3.5">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <SlidersHorizontal className="h-4 w-4 shrink-0 text-[var(--accent-primary)]" />
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                Run Configuration
              </h3>
              <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-sans text-[11px] font-medium text-[var(--text-secondary)]">
                {modeLabel}
              </span>
            </div>
            <p className="mt-1 truncate text-xs text-[var(--text-muted)]" title={run.query}>
              {run.query}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <CopyButton text={copyPayload} label="Copy JSON" />
            <button
              type="button"
              onClick={onClose}
              aria-label="Close run configuration"
              className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-[var(--border-subtle)] text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {warnings.length > 0 && (
            <div className="flex items-start gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--status-warning-soft)] px-3 py-2.5 text-xs text-[var(--status-warning)]">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <div className="space-y-1">
                {warnings.map((msg) => (
                  <p key={msg}>{msg}</p>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-cols-[minmax(120px,1.1fr)_minmax(0,1.4fr)_minmax(0,1.4fr)] gap-3 px-3 text-[11px] font-semibold uppercase tracking-wider">
            <span className="text-[var(--text-muted)]">Setting</span>
            <span className="inline-flex items-center gap-1.5 text-[var(--side-a)]">
              <span aria-hidden="true" className="h-2 w-2 rounded-full bg-[var(--side-a)]" />
              Side A
            </span>
            <span className="inline-flex items-center gap-1.5 text-[var(--side-b)]">
              <span aria-hidden="true" className="h-2 w-2 rounded-full bg-[var(--side-b)]" />
              Side B
            </span>
          </div>

          <SectionTable title="Model & Indexed Strategy" rows={modelRows} />
          <SectionTable title="Retrieval & Reranking" rows={retrievalRows} />
          <SectionTable title="Generation & Evaluation" rows={generationRows} />
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-3">
          <button
            type="button"
            onClick={onClose}
            className="cursor-pointer rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-3.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            Close
          </button>
          <button
            type="button"
            disabled={applyDisabled}
            onClick={() => onApplyConfig(run)}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-[var(--accent-primary)] px-3.5 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Check className="h-3.5 w-3.5" />
            <span>Set this config</span>
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}
