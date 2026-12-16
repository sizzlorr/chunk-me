import {
  ChevronDown,
  FlaskConical,
  ListChecks,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import type { ReactNode } from "react";
import type {
  ArenaMode,
  IndexJobStatus,
  ModelCatalogItem,
  SidePipelineConfig,
} from "../../api/types";
import {
  describeActiveCustomizations,
  formatChunkingAdvancedTags,
} from "../../utils/pipelineConfig";
import { Tooltip } from "../ui/Tooltip";
import { ProviderIcon, resolveModelDisplay } from "./ModelSelect";
import { PipelineConfigDrawer } from "./PipelineConfigDrawer";

export type ExperimentPresetId =
  | "models"
  | "strategies"
  | "clean_baseline"
  | "hybrid_vs_dense"
  | "rerank_on_vs_off"
  | "rerank_minilm_vs_llm"
  | "hydration_on_vs_off"
  | "citations_strict_vs_free";

interface ArenaControlsProps {
  models: ModelCatalogItem[];
  readyIndexes: IndexJobStatus[];
  mode: ArenaMode;
  indexAId: string;
  indexBId: string;
  modelA: string;
  modelB: string;
  judgeModel: string;
  runEval?: boolean;
  configA: SidePipelineConfig;
  configB: SidePipelineConfig;
  activePreset: ExperimentPresetId | null;
  showPresets?: boolean;
  disabled: boolean;
  runCount: number;
  clearingHistory: boolean;
  batchOpen?: boolean;
  batchBadge?: string | null;
  batchContent?: ReactNode;
  configOpen: boolean;
  onModeChange: (mode: ArenaMode) => void;
  onIndexAChange: (id: string) => void;
  onIndexBChange: (id: string) => void;
  onModelAChange: (id: string) => void;
  onModelBChange: (id: string) => void;
  onJudgeModelChange: (id: string) => void;
  onRunEvalChange?: (next: boolean) => void;
  onConfigOpenChange: (open: boolean) => void;
  onToggleBatch?: () => void;
  onConfigAChange: (next: SidePipelineConfig) => void;
  onConfigBChange: (next: SidePipelineConfig) => void;
  onSelectPreset: (preset: ExperimentPresetId) => void;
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

export function ArenaControls({
  models,
  readyIndexes,
  mode,
  indexAId,
  indexBId,
  modelA,
  modelB,
  judgeModel,
  runEval = true,
  configA,
  configB,
  activePreset,
  showPresets = false,
  disabled,
  runCount,
  clearingHistory,
  batchOpen = false,
  batchBadge = null,
  batchContent = null,
  configOpen,
  onModeChange,
  onIndexAChange,
  onIndexBChange,
  onModelAChange,
  onModelBChange,
  onJudgeModelChange,
  onRunEvalChange,
  onConfigOpenChange,
  onToggleBatch,
  onConfigAChange,
  onConfigBChange,
  onSelectPreset,
  onClearHistory,
}: ArenaControlsProps) {

  const canCompareStrategies = readyIndexes.length >= 2;
  const hasParentChildIndex = readyIndexes.some((idx) => idx.strategy === "parent_child");
  const indexA = readyIndexes.find((idx) => idx.id === indexAId);
  const indexB = readyIndexes.find((idx) => idx.id === indexBId);
  const modelADisplay = resolveModelDisplay(modelA, models);
  const modelBDisplay = resolveModelDisplay(modelB, models);

  const strategyDiffPill =
    mode === "strategy_comparison" && indexA && indexB && indexA.id !== indexB.id
      ? indexA.strategy !== indexB.strategy
        ? `Strategy: ${indexA.strategy.replace("_", "-")} vs ${indexB.strategy.replace("_", "-")}`
        : `${indexA.strategy.replace("_", "-")}: ${formatSameStrategyTag(indexA)} vs ${formatSameStrategyTag(indexB)}`
      : null;

  const activePills = [
    ...(strategyDiffPill ? [strategyDiffPill] : []),
    ...describeActiveCustomizations(configA, configB),
  ];

  const modeOptions: Array<{
    id: ArenaMode;
    label: string;
    tooltip: string;
    modeDisabled?: boolean;
  }> = [
    {
      id: "model_comparison",
      label: "Model A vs B",
      tooltip: "Compare two AI models on a single shared chunking index and shared pipeline settings.",
    },
    {
      id: "strategy_comparison",
      label: "Strategy A vs B",
      tooltip: canCompareStrategies
        ? "Compare two chunking indexes using a single shared AI model and shared pipeline settings."
        : "Index at least 2 strategies on this document to compare chunking strategies.",
      modeDisabled: !canCompareStrategies,
    },
    {
      id: "ablation",
      label: "Pipeline Ablation",
      tooltip:
        "Compare Side A vs Side B retrieval, prompt, or generation settings on a single shared model and shared index.",
    },
  ];

  const presets: Array<{
    id: ExperimentPresetId;
    label: string;
    tooltip: string;
    presetDisabled?: boolean;
  }> = [
    {
      id: "models",
      label: "Models A vs B",
      tooltip: "Compare two AI models side-by-side using the exact same passages.",
    },
    {
      id: "strategies",
      label: "Strategies A vs B",
      tooltip: canCompareStrategies
        ? "Compare two different ways of splitting your document using the same AI model."
        : "Add and finish indexing at least 2 strategies on this document to unlock this preset.",
      presetDisabled: !canCompareStrategies,
    },
    {
      id: "clean_baseline",
      label: "Clean Baseline",
      tooltip:
        "Disable FlashRank reranking, Parent Hydration, Metadata Headers, and OR keyword fallback to benchmark a clean baseline.",
    },
    {
      id: "hybrid_vs_dense",
      label: "Hybrid vs Dense",
      tooltip: "Test combined meaning + keyword search (Hybrid RRF) against meaning-only (Dense) search.",
    },
    {
      id: "rerank_on_vs_off",
      label: "FlashRank ON vs OFF",
      tooltip: "Test whether smart cross-encoder reranking improves answer quality on your document.",
    },
    {
      id: "rerank_minilm_vs_llm",
      label: "MiniLM vs LLM Rerank",
      tooltip: "Compare fast local MiniLM-L12 ONNX reranking against table-aware LLM listwise reranking.",
    },
    {
      id: "hydration_on_vs_off",
      label: "Hydration ON vs OFF",
      tooltip: hasParentChildIndex
        ? "Compare expanding child matches to full parent passages vs using the concise child snippets directly."
        : "Requires a ready Parent-Child index on this document.",
      presetDisabled: !hasParentChildIndex,
    },
    {
      id: "citations_strict_vs_free",
      label: "Strict vs Free Citations",
      tooltip: "Compare strict inline [1] citation rules vs freeform writing (scored fairly on faithfulness & relevancy).",
    },
  ];

  return (
    <div className="relative z-30 shrink-0 border-b border-slate-800/80 bg-slate-950/90 px-5 py-2.5 lg:px-6">
      <div className="mx-auto w-full max-w-7xl space-y-2">
        {/* Row 1: Mode Switcher + Optional Presets + Configure Drawer + Clear */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <div
              role="group"
              aria-label="Arena comparison mode"
              className="inline-flex items-center rounded-lg border border-slate-800 bg-slate-900/80 p-0.5"
            >
              {modeOptions.map((option) => {
                const isActive = mode === option.id;
                return (
                  <Tooltip
                    key={option.id}
                    align="left"
                    position="bottom"
                    focusable={false}
                    content={option.tooltip}
                  >
                    <button
                      type="button"
                      disabled={disabled || option.modeDisabled}
                      aria-pressed={isActive}
                      onClick={() => onModeChange(option.id)}
                      className={`rounded-md px-2.5 py-1 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${
                        isActive
                          ? "bg-cyan-500/20 text-cyan-200 shadow-sm ring-1 ring-cyan-500/40"
                          : "text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {option.label}
                    </button>
                  </Tooltip>
                );
              })}
            </div>
            {showPresets && (
            <div className="flex flex-wrap items-center gap-1">
              <span className="mr-1 inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <FlaskConical className="h-3.5 w-3.5 text-cyan-400" />
                <span className="hidden sm:inline">Presets</span>
              </span>
              {presets.map((preset) => {
                const isActive = activePreset === preset.id;
                return (
                  <Tooltip
                    key={preset.id}
                    align="left"
                    position="bottom"
                    focusable={false}
                    content={preset.tooltip}
                  >
                    <button
                      type="button"
                      disabled={disabled || preset.presetDisabled}
                      onClick={() => onSelectPreset(preset.id)}
                      className={`rounded-lg border px-2 py-1 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${
                        isActive
                          ? "border-cyan-500/50 bg-cyan-500/15 text-cyan-200"
                          : "border-slate-800 bg-slate-900/80 text-slate-300 hover:border-slate-700 hover:text-white"
                      }`}
                    >
                      {preset.label}
                    </button>
                  </Tooltip>
                );
              })}
            </div>
          )}
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            {onToggleBatch && (
              <button
                type="button"
                aria-expanded={batchOpen}
                onClick={onToggleBatch}
                className={`inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 font-medium transition ${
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
              className={`inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 font-medium transition ${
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
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 text-xs text-slate-300 transition hover:border-rose-500/40 hover:bg-rose-950/50 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">
                  {clearingHistory ? "Clearing..." : "Clear"}
                </span>
              </button>
            )}
          </div>
        </div>

        {/* Row 2: Compact Side A & Side B Summary Cards (hidden while Configure A / B is open) */}
        {!configOpen && (
          <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
            <button
              type="button"
              disabled={disabled}
              aria-expanded={configOpen}
              onClick={() => onConfigOpenChange(!configOpen)}
              className="flex w-full items-center gap-2 rounded-xl border border-cyan-500/25 bg-slate-900/60 px-2.5 py-2 text-left transition hover:border-cyan-500/45 hover:bg-slate-900/90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span className="shrink-0 rounded border border-cyan-500/35 bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase text-cyan-200">
                Side A
              </span>
              <span className="flex min-w-0 flex-1 items-center gap-1.5">
                <ProviderIcon provider={modelADisplay.provider} />
                <span className="truncate text-xs font-medium text-slate-100">
                  {modelADisplay.label}
                </span>
              </span>
              {indexA && (
                <span className="shrink-0 rounded-md border border-slate-800 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                  {indexA.strategy.replace("_", "-")}
                </span>
              )}
            </button>

            <button
              type="button"
              disabled={disabled}
              aria-expanded={configOpen}
              onClick={() => onConfigOpenChange(!configOpen)}
              className="flex w-full items-center gap-2 rounded-xl border border-indigo-500/25 bg-slate-900/60 px-2.5 py-2 text-left transition hover:border-indigo-500/45 hover:bg-slate-900/90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span className="shrink-0 rounded border border-indigo-500/35 bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase text-indigo-200">
                Side B
              </span>
              <span className="flex min-w-0 flex-1 items-center gap-1.5">
                <ProviderIcon provider={modelBDisplay.provider} />
                <span className="truncate text-xs font-medium text-slate-100">
                  {modelBDisplay.label}
                </span>
              </span>
              {indexB && (
                <span className="shrink-0 rounded-md border border-slate-800 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                  {indexB.strategy.replace("_", "-")}
                </span>
              )}
            </button>
          </div>
        )}

        {/* Row 3: Active Diff / Customization Pills (shown when drawer is collapsed) */}
        {!configOpen && activePills.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            {activePills.map((pill) => (
              <button
                key={pill}
                type="button"
                onClick={() => onConfigOpenChange(true)}
                className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] font-medium text-cyan-200 transition hover:border-cyan-400/60 hover:bg-cyan-500/20"
              >
                {pill}
              </button>
            ))}
          </div>
        )}

      </div>

      {(configOpen || (batchOpen && batchContent)) && (
        <div className="pointer-events-none absolute inset-x-0 top-full z-30 px-5 pt-2.5 lg:px-6">
          <div className="pointer-events-auto mx-auto w-full max-w-7xl">
            {configOpen && (
              <PipelineConfigDrawer
                mode={mode}
                configA={configA}
                configB={configB}
                onChangeA={onConfigAChange}
                onChangeB={onConfigBChange}
                readyIndexes={readyIndexes}
                indexAId={indexAId}
                indexBId={indexBId}
                onIndexAChange={onIndexAChange}
                onIndexBChange={onIndexBChange}
                models={models}
                modelA={modelA}
                modelB={modelB}
                judgeModel={judgeModel}
                runEval={runEval}
                onModelAChange={onModelAChange}
                onModelBChange={onModelBChange}
                onJudgeModelChange={onJudgeModelChange}
                onRunEvalChange={onRunEvalChange}
                disabled={disabled}
                onClose={() => onConfigOpenChange(false)}
              />
            )}
            {batchOpen && batchContent}
          </div>
        </div>
      )}
    </div>
  );
}
