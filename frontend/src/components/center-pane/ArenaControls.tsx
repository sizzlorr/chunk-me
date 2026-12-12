import {
  ChevronDown,
  FlaskConical,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import type {
  ArenaMode,
  IndexJobStatus,
  ModelCatalogItem,
  SidePipelineConfig,
} from "../../api/types";
import { describeActiveCustomizations } from "../../utils/pipelineConfig";
import { Tooltip } from "../ui/Tooltip";
import { ProviderIcon, resolveModelDisplay } from "./ModelSelect";
import { PipelineConfigDrawer } from "./PipelineConfigDrawer";

export type ExperimentPresetId =
  | "models"
  | "strategies"
  | "hybrid_vs_dense"
  | "rerank_on_vs_off"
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
  configA: SidePipelineConfig;
  configB: SidePipelineConfig;
  activePreset: ExperimentPresetId | null;
  showPresets?: boolean;
  disabled: boolean;
  runCount: number;
  clearingHistory: boolean;
  onModeChange: (mode: ArenaMode) => void;
  onIndexAChange: (id: string) => void;
  onIndexBChange: (id: string) => void;
  onModelAChange: (id: string) => void;
  onModelBChange: (id: string) => void;
  onJudgeModelChange: (id: string) => void;
  onConfigAChange: (next: SidePipelineConfig) => void;
  onConfigBChange: (next: SidePipelineConfig) => void;
  onSelectPreset: (preset: ExperimentPresetId) => void;
  onClearHistory: () => void;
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
  configA,
  configB,
  activePreset,
  showPresets = false,
  disabled,
  runCount,
  clearingHistory,
  onModeChange,
  onIndexAChange,
  onIndexBChange,
  onModelAChange,
  onModelBChange,
  onJudgeModelChange,
  onConfigAChange,
  onConfigBChange,
  onSelectPreset,
  onClearHistory,
}: ArenaControlsProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);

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
        : `Index: #${indexA.config_hash.slice(0, 6)} vs #${indexB.config_hash.slice(0, 6)}`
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
    <div className="shrink-0 border-b border-slate-800/80 bg-slate-950/90 px-6 py-3">
      <div className="mx-auto w-full max-w-7xl space-y-2.5">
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
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="Open retrieval, prompt, and generation controls for Side A and Side B."
            >
              <button
                type="button"
                aria-expanded={drawerOpen}
                onClick={() => setDrawerOpen((prev) => !prev)}
                className={`inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 font-medium transition ${
                  drawerOpen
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
                    drawerOpen ? "rotate-180" : ""
                  }`}
                />
              </button>
            </Tooltip>

            {runCount > 0 && (
              <Tooltip
                align="right"
                position="bottom"
                focusable={false}
                content="Delete all saved Arena comparison runs for this document in your current session."
              >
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
              </Tooltip>
            )}
          </div>
        </div>

        {/* Row 2: Compact Side A & Side B Summary Cards */}
        <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
          <Tooltip
            align="left"
            position="bottom"
            focusable={false}
            className="w-full"
            content="Click to configure Side A model, strategy, and pipeline settings."
          >
            <button
              type="button"
              disabled={disabled}
              aria-expanded={drawerOpen}
              onClick={() => setDrawerOpen((prev) => !prev)}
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
          </Tooltip>

          <Tooltip
            align="right"
            position="bottom"
            focusable={false}
            className="w-full"
            content="Click to configure Side B model, strategy, and pipeline settings."
          >
            <button
              type="button"
              disabled={disabled}
              aria-expanded={drawerOpen}
              onClick={() => setDrawerOpen((prev) => !prev)}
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
          </Tooltip>
        </div>

        {/* Row 3: Active Diff / Customization Pills (shown when drawer is collapsed) */}
        {!drawerOpen && activePills.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            {activePills.map((pill) => (
              <button
                key={pill}
                type="button"
                onClick={() => setDrawerOpen(true)}
                className="rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] font-medium text-cyan-200 transition hover:border-cyan-400/60 hover:bg-cyan-500/20"
              >
                {pill}
              </button>
            ))}
          </div>
        )}

        {/* Collapsible Configure A / B Drawer */}
        {drawerOpen && (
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
            onModelAChange={onModelAChange}
            onModelBChange={onModelBChange}
            onJudgeModelChange={onJudgeModelChange}
            disabled={disabled}
            onClose={() => setDrawerOpen(false)}
          />
        )}
      </div>
    </div>
  );
}
