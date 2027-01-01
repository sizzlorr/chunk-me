import {
  ChevronDown,
  ListChecks,
  ScrollText,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import type {
  ArenaMode,
  IndexJobStatus,
  ModelCatalogItem,
  SidePipelineConfig,
} from "../../api/types";
import { getIndexDisplayName } from "../../utils/format";
import {
  DEFAULT_SIDE_PIPELINE_CONFIG,
  areSideConfigsEqual,
  createCleanBaselineSideConfig,
  describeActiveCustomizations,
  formatChunkingAdvancedTags,
  formatRetrievalModeShort,
} from "../../utils/pipelineConfig";
import { resolveModelDisplay } from "./ModelSelect";

export interface ArenaModeOption {
  id: ArenaMode;
  label: string;
  shortDesc: string;
  tooltip: string;
  modeDisabled?: boolean;
}

export function getArenaModeOptions(canCompareStrategies: boolean): ArenaModeOption[] {
  return [
    {
      id: "model_comparison",
      label: "Model A vs B",
      shortDesc: "Two AI models, shared index & pipeline",
      tooltip: "Compare two AI models on a single shared chunking index and shared pipeline settings.",
    },
    {
      id: "strategy_comparison",
      label: "Strategy A vs B",
      shortDesc: canCompareStrategies
        ? "Two chunking indexes, shared AI model"
        : "Requires 2+ ready indexes on this document",
      tooltip: canCompareStrategies
        ? "Compare two chunking indexes using a single shared AI model and shared pipeline settings."
        : "Index at least 2 strategies on this document to compare chunking strategies.",
      modeDisabled: !canCompareStrategies,
    },
    {
      id: "ablation",
      label: "Pipeline Ablation",
      shortDesc: "Side A vs B retrieval/prompt knobs, shared model & index",
      tooltip:
        "Compare Side A vs Side B retrieval, prompt, or generation settings on a single shared model and shared index.",
    },
  ];
}

interface ArenaControlsProps {
  models: ModelCatalogItem[];
  readyIndexes: IndexJobStatus[];
  mode: ArenaMode;
  indexAId: string;
  indexBId: string;
  modelA: string;
  modelB: string;
  configA: SidePipelineConfig;
  configB: SidePipelineConfig;
  disabled: boolean;
  runCount: number;
  clearingHistory: boolean;
  batchOpen?: boolean;
  batchBadge?: string | null;
  hasDocumentInstructions?: boolean;
  onToggleDocRules?: () => void;
  configOpen: boolean;
  onConfigOpenChange: (open: boolean) => void;
  onToggleBatch?: () => void;
  onClearHistory: () => void;
}

function formatSameStrategyTag(idx: IndexJobStatus): string {
  const cfg = idx.config;
  const suffix = [
    ...formatChunkingAdvancedTags(cfg),
    ...(cfg.contextual_prefix ? ["+prefix"] : []),
  ]
    .map((tag) => ` ${tag}`)
    .join("");
  const provider = cfg.embedding_provider === "openrouter" ? " · OpenRouter" : "";
  switch (cfg.strategy) {
    case "recursive":
      return `${cfg.chunk_size}/${cfg.chunk_overlap}${suffix}${provider}`;
    case "parent_child":
      return `${cfg.parent_chunk_size}/${cfg.child_chunk_size}${suffix}${provider}`;
    case "semantic":
      return `t=${cfg.breakpoint_threshold}${cfg.max_chunk_size ? ` max=${cfg.max_chunk_size}` : ""}${suffix}${provider}`;
    case "markdown":
      return `max=${cfg.max_chunk_size}${suffix}${provider}`;
  }
}

function formatAblationSideCompact(cfg: SidePipelineConfig, isParentChild: boolean): string {
  const parts = [formatRetrievalModeShort(cfg.retrieval_mode)];
  if (cfg.use_reranker) {
    parts.push("Rerank");
  }
  parts.push(`K=${cfg.top_k}`);
  if (isParentChild && cfg.hydrate_parents) {
    parts.push("Hydrate");
  }
  if (!cfg.strict_citations) {
    parts.push("Free Cit");
  }
  return parts.join(" · ");
}

export function ArenaControls({
  models,
  readyIndexes,
  mode,
  indexAId,
  indexBId,
  modelA,
  modelB,
  configA,
  configB,
  disabled,
  runCount,
  clearingHistory,
  batchOpen = false,
  batchBadge = null,
  hasDocumentInstructions = false,
  onToggleDocRules,
  configOpen,
  onConfigOpenChange,
  onToggleBatch,
  onClearHistory,
}: ArenaControlsProps) {
  const canCompareStrategies = readyIndexes.length >= 2;
  const indexA = readyIndexes.find((idx) => idx.id === indexAId);
  const indexB = readyIndexes.find((idx) => idx.id === indexBId);
  const modelADisplay = resolveModelDisplay(modelA, models);
  const modelBDisplay = resolveModelDisplay(modelB, models);
  const sharedIsParentChild = indexA?.strategy === "parent_child";

  const modeOptions = getArenaModeOptions(canCompareStrategies);
  const activeModeOption = modeOptions.find((opt) => opt.id === mode) ?? modeOptions[0];

  const indexAName = getIndexDisplayName(indexA, "");
  const indexBName = getIndexDisplayName(indexB, "");

  const strategyDiffPill =
    mode === "strategy_comparison" && indexA && indexB && indexA.id !== indexB.id
      ? indexAName !== indexBName
        ? `Strategy: ${indexAName} vs ${indexBName}`
        : `${indexAName}: ${formatSameStrategyTag(indexA)} vs ${formatSameStrategyTag(indexB)}`
      : null;

  const activePills = [
    ...(strategyDiffPill ? [strategyDiffPill] : []),
    ...describeActiveCustomizations(configA, configB),
  ];

  const summaryA =
    mode === "model_comparison"
      ? modelADisplay.label
      : mode === "strategy_comparison"
        ? indexA
          ? indexA.name?.trim()
            ? indexAName
            : `${indexAName} (${formatSameStrategyTag(indexA)})`
          : "Select index"
        : formatAblationSideCompact(configA, sharedIsParentChild);

  const summaryB =
    mode === "model_comparison"
      ? modelBDisplay.label
      : mode === "strategy_comparison"
        ? indexB
          ? indexB.name?.trim()
            ? indexBName
            : `${indexBName} (${formatSameStrategyTag(indexB)})`
          : "Select index"
        : formatAblationSideCompact(configB, sharedIsParentChild);

  const useA = configA.use_custom_instructions ?? true;
  const useB = mode === "ablation" ? (configB.use_custom_instructions ?? true) : useA;
  const docRulesActive = useA || useB;
  const docRulesLabel =
    mode === "ablation"
      ? useA && useB
        ? "On"
        : useA
          ? "A only"
          : useB
            ? "B only"
            : "Off"
      : useA
        ? "On"
        : "Off";

  const cleanBaseline = createCleanBaselineSideConfig();
  const isCleanBaseline =
    areSideConfigsEqual(configA, cleanBaseline) && areSideConfigsEqual(configB, cleanBaseline);
  const isDefaults =
    areSideConfigsEqual(configA, DEFAULT_SIDE_PIPELINE_CONFIG) &&
    areSideConfigsEqual(configB, DEFAULT_SIDE_PIPELINE_CONFIG);
  const configStateLabel = isCleanBaseline
    ? "Clean Baseline"
    : isDefaults
      ? "Defaults"
      : "Customized";

  const pillTooltip = [
    activeModeOption.tooltip,
    `Side A: ${summaryA} · Side B: ${summaryB}`,
    ...(isCleanBaseline && !strategyDiffPill
      ? ["Clean Baseline"]
      : activePills.length > 0
        ? [`Active: ${activePills.join(" · ")}`]
        : [configStateLabel]),
  ].join("\n");

  return (
    <div className="relative z-20 shrink-0 bg-transparent px-4 py-2 lg:px-6">
      <div className="mx-auto flex min-h-[32px] w-full max-w-4xl items-center justify-between gap-2">
        <button
          type="button"
          aria-expanded={configOpen}
          title={pillTooltip}
          onClick={() => onConfigOpenChange(!configOpen)}
          className={`group flex h-8 min-w-0 max-w-full cursor-pointer items-center gap-2 rounded-full border px-3 text-xs transition ${
            configOpen
              ? "border-[var(--accent-primary)] bg-[var(--accent-soft)] text-[var(--text-primary)]"
              : "border-[var(--border-strong)] bg-transparent text-[var(--text-secondary)] hover:border-[var(--accent-primary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          }`}
        >
          <SlidersHorizontal className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] group-hover:text-[var(--text-primary)]" />
          <span className="shrink-0 font-sans font-semibold text-[var(--text-primary)]">
            {activeModeOption.label}
          </span>
          <span
            aria-hidden="true"
            className="hidden h-3 w-px shrink-0 bg-[var(--border-subtle)] sm:inline-block"
          />
          <span className="hidden min-w-0 items-center gap-1.5 font-sans text-xs text-[var(--text-secondary)] sm:inline-flex">
            <span
              aria-hidden="true"
              className="h-2 w-2 shrink-0 rounded-full bg-[var(--side-a)]"
            />
            <span className="max-w-[160px] truncate lg:max-w-[220px]">{summaryA}</span>
            <span className="shrink-0 text-[var(--text-muted)]">vs</span>
            <span
              aria-hidden="true"
              className="h-2 w-2 shrink-0 rounded-full bg-[var(--side-b)]"
            />
            <span className="max-w-[160px] truncate lg:max-w-[220px]">{summaryB}</span>
          </span>
          {isCleanBaseline && !strategyDiffPill ? (
            <span className="hidden shrink-0 font-sans text-[11px] font-medium text-[var(--status-success)] md:inline">
              · Clean Baseline
            </span>
          ) : activePills.length > 0 ? (
            <span className="shrink-0 rounded-full bg-[var(--accent-soft)] px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums leading-none text-[var(--accent-primary)]">
              {activePills.length}
            </span>
          ) : (
            <span className="hidden shrink-0 font-sans text-[11px] font-normal text-[var(--text-muted)] md:inline">
              · {isDefaults ? "Defaults" : "Customized"}
            </span>
          )}
          <ChevronDown
            className={`h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform ${
              configOpen ? "rotate-180" : ""
            }`}
          />
        </button>

        <div className="flex shrink-0 items-center gap-1.5 text-xs">
          {hasDocumentInstructions && onToggleDocRules && (
            <button
              type="button"
              role="switch"
              aria-checked={docRulesActive}
              disabled={disabled}
              onClick={onToggleDocRules}
              title="Toggle document custom instructions for the next Arena run"
              className={`inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-full border px-3 font-medium transition disabled:cursor-not-allowed disabled:opacity-45 ${
                docRulesActive
                  ? "border-[var(--accent-primary)] bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                  : "border-[var(--border-strong)] bg-transparent text-[var(--text-secondary)] hover:border-[var(--accent-primary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              }`}
            >
              <ScrollText className="h-3.5 w-3.5" />
              <span className="hidden md:inline">Doc Rules: {docRulesLabel}</span>
              <span className="md:hidden">Rules</span>
            </button>
          )}
          {onToggleBatch && (
            <button
              type="button"
              aria-expanded={batchOpen}
              onClick={onToggleBatch}
              className={`inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-full border px-3 font-medium transition ${
                batchOpen
                  ? "border-[var(--accent-primary)] bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                  : "border-[var(--border-strong)] bg-transparent text-[var(--text-secondary)] hover:border-[var(--accent-primary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              }`}
            >
              <ListChecks className="h-3.5 w-3.5" />
              <span>Batch</span>
              {batchBadge && (
                <span className="rounded-full bg-[var(--accent-soft)] px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums leading-none text-[var(--accent-primary)]">
                  {batchBadge}
                </span>
              )}
            </button>
          )}
          {runCount > 0 && (
            <button
              type="button"
              disabled={disabled || clearingHistory}
              onClick={onClearHistory}
              aria-label="Clear Arena history"
              className="inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-full border border-[var(--border-strong)] bg-transparent px-3 text-xs font-medium text-[var(--text-secondary)] transition hover:border-[var(--status-danger)] hover:bg-[var(--status-danger-soft)] hover:text-[var(--status-danger)] disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Trash2 className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">
                {clearingHistory ? "Clearing..." : "Clear"}
              </span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
