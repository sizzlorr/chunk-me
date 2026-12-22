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
  describeActiveCustomizations,
  formatChunkingAdvancedTags,
  formatRetrievalModeShort,
} from "../../utils/pipelineConfig";
import { ProviderIcon, resolveModelDisplay } from "./ModelSelect";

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

function formatAblationSideSummary(
  cfg: SidePipelineConfig,
  isParentChild: boolean
): string {
  const parts = [
    formatRetrievalModeShort(cfg.retrieval_mode),
    cfg.use_reranker ? "Rerank ON" : "Rerank OFF",
    `K=${cfg.top_k}`,
  ];
  if (isParentChild) {
    parts.push(cfg.hydrate_parents ? "Hydration ON" : "Hydration OFF");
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

  return (
    <div className="relative z-20 shrink-0 border-b border-slate-800/80 bg-slate-950/90 px-4 py-2.5 lg:px-6">
      <div className="mx-auto w-full max-w-7xl space-y-2">
        {/* Row 1: Read-only Mode Label + Batch + Configure A / B + Clear */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div title={activeModeOption.tooltip} className="inline-flex items-center gap-1.5 text-xs">
            <span className="hidden text-[11px] font-semibold uppercase tracking-wider text-slate-500 sm:inline">
              Mode
            </span>
            <span className="font-semibold text-slate-200">{activeModeOption.label}</span>
          </div>

          <div className="flex flex-wrap items-center justify-end gap-1.5 text-xs sm:gap-2">
            {hasDocumentInstructions && onToggleDocRules && (
              <button
                type="button"
                role="switch"
                aria-checked={docRulesActive}
                disabled={disabled}
                onClick={onToggleDocRules}
                title="Toggle document custom instructions for the next Arena run"
                className={`inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 font-medium transition disabled:cursor-not-allowed disabled:opacity-45 ${
                  docRulesActive
                    ? "border-cyan-500/45 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/20"
                    : "border-slate-800 bg-slate-900/80 text-slate-400 hover:border-slate-700 hover:text-slate-200"
                }`}
              >
                <ScrollText className="h-3.5 w-3.5 text-cyan-400" />
                <span>Doc Rules: {docRulesLabel}</span>
              </button>
            )}
            {onToggleBatch && (
              <button
                type="button"
                aria-expanded={batchOpen}
                onClick={onToggleBatch}
                className={`inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 font-medium transition ${
                  batchOpen
                    ? "border-indigo-500/50 bg-indigo-500/15 text-indigo-200"
                    : "border-slate-800 bg-slate-900/80 text-slate-200 hover:border-slate-700 hover:bg-slate-900"
                }`}
              >
                <ListChecks className="h-3.5 w-3.5 text-indigo-400" />
                <span>Batch</span>
                {batchBadge && (
                  <span className="rounded-full bg-indigo-500/20 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-200">
                    {batchBadge}
                  </span>
                )}
                <ChevronDown
                  className={`h-3.5 w-3.5 text-slate-400 transition-transform ${
                    batchOpen ? "rotate-180" : ""
                  }`}
                />
              </button>
            )}
            <button
              type="button"
              aria-expanded={configOpen}
              onClick={() => onConfigOpenChange(!configOpen)}
              className={`inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 font-medium transition ${
                configOpen
                  ? "border-cyan-500/50 bg-cyan-500/15 text-cyan-200"
                  : "border-slate-800 bg-slate-900/80 text-slate-200 hover:border-slate-700 hover:bg-slate-900"
              }`}
            >
              <SlidersHorizontal className="h-3.5 w-3.5 text-cyan-400" />
              <span>Configure A / B</span>
              {activePills.length > 0 && (
                <span className="rounded-full bg-cyan-500/20 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-200">
                  {activePills.length}
                </span>
              )}
              <ChevronDown
                className={`h-3.5 w-3.5 text-slate-400 transition-transform ${
                  configOpen ? "rotate-180" : ""
                }`}
              />
            </button>

            {runCount > 0 && (
              <button
                type="button"
                disabled={disabled || clearingHistory}
                onClick={onClearHistory}
                aria-label="Clear Arena history"
                className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 text-xs text-slate-300 transition hover:border-rose-500/40 hover:bg-rose-950/50 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">
                  {clearingHistory ? "Clearing..." : "Clear"}
                </span>
              </button>
            )}
          </div>
        </div>

        {/* Row 2: Read-Only Side A & Side B Status Strip (hidden while Configure A / B is open) */}
        {!configOpen && (
          <div className="grid grid-cols-1 divide-y divide-slate-800/70 rounded-lg border border-slate-800/60 bg-slate-900/30 xl:grid-cols-2 xl:divide-x xl:divide-y-0">
            <div className="flex min-w-0 items-center gap-2 px-3 py-1.5 text-left">
              <span className="shrink-0 font-mono text-[11px] font-semibold uppercase tracking-wide text-cyan-400">
                Side A
              </span>
              {mode === "model_comparison" && (
                <>
                  <span className="flex min-w-0 flex-1 items-center gap-1.5">
                    <ProviderIcon provider={modelADisplay.provider} />
                    <span className="truncate text-xs font-medium text-slate-200">
                      {modelADisplay.label}
                    </span>
                  </span>
                  {indexA && (
                    <span className="shrink-0 font-mono text-[11px] text-slate-400">
                      {indexAName}
                    </span>
                  )}
                </>
              )}
              {mode === "strategy_comparison" && (
                <>
                  <span className="min-w-0 flex-1 truncate text-xs font-medium text-slate-200">
                    {indexA
                      ? indexA.name?.trim()
                        ? indexAName
                        : `${indexAName} (${formatSameStrategyTag(indexA)})`
                      : "Select index"}
                  </span>
                  <span className="hidden shrink-0 items-center gap-1 text-[11px] text-slate-400 sm:inline-flex">
                    <ProviderIcon provider={modelADisplay.provider} />
                    <span className="max-w-[120px] truncate">{modelADisplay.label}</span>
                  </span>
                </>
              )}
              {mode === "ablation" && (
                <>
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-slate-300">
                    {formatAblationSideSummary(configA, sharedIsParentChild)}
                  </span>
                  <span className="hidden shrink-0 text-[11px] text-slate-400 sm:inline-block">
                    {modelADisplay.label}
                  </span>
                </>
              )}
            </div>

            <div className="flex min-w-0 items-center gap-2 px-3 py-1.5 text-left">
              <span className="shrink-0 font-mono text-[11px] font-semibold uppercase tracking-wide text-indigo-400">
                Side B
              </span>
              {mode === "model_comparison" && (
                <>
                  <span className="flex min-w-0 flex-1 items-center gap-1.5">
                    <ProviderIcon provider={modelBDisplay.provider} />
                    <span className="truncate text-xs font-medium text-slate-200">
                      {modelBDisplay.label}
                    </span>
                  </span>
                  {indexB && (
                    <span className="shrink-0 font-mono text-[11px] text-slate-400">
                      {indexBName}
                    </span>
                  )}
                </>
              )}
              {mode === "strategy_comparison" && (
                <>
                  <span className="min-w-0 flex-1 truncate text-xs font-medium text-slate-200">
                    {indexB
                      ? indexB.name?.trim()
                        ? indexBName
                        : `${indexBName} (${formatSameStrategyTag(indexB)})`
                      : "Select index"}
                  </span>
                  <span className="hidden shrink-0 items-center gap-1 text-[11px] text-slate-400 sm:inline-flex">
                    <ProviderIcon provider={modelADisplay.provider} />
                    <span className="max-w-[120px] truncate">{modelADisplay.label}</span>
                  </span>
                </>
              )}
              {mode === "ablation" && (
                <>
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-slate-300">
                    {formatAblationSideSummary(configB, sharedIsParentChild)}
                  </span>
                  {indexA && (
                    <span className="hidden shrink-0 font-mono text-[11px] text-slate-400 sm:inline-block">
                      {indexAName}
                    </span>
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {/* Row 3: Active Diff / Customization Tags (shown when drawer is collapsed) */}
        {!configOpen && activePills.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            {activePills.map((pill) => (
              <span
                key={pill}
                className="rounded bg-slate-900/80 px-1.5 py-0.5 font-mono text-[11px] text-cyan-300/90"
              >
                {pill}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
