import { ArrowLeftRight, Check, Copy, RotateCcw, Scale, SlidersHorizontal } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type {
  ArenaMode,
  ConfigPreset,
  IndexJobStatus,
  ModelCatalogItem,
  SessionRole,
  SidePipelineConfig,
} from "../../api/types";
import {
  areSideConfigsEqual,
  createCleanBaselineSideConfig,
  createSideConfig,
  describePipelineDiffs,
} from "../../utils/pipelineConfig";
import { Tooltip } from "../ui/Tooltip";
import { getArenaModeOptions } from "./ArenaControls";
import { ModelSelect } from "./ModelSelect";
import { ModeSetupSection } from "./pipeline-config/ModeSetupSection";

interface PipelineConfigDrawerProps {
  mode: ArenaMode;
  onModeChange: (mode: ArenaMode) => void;
  configA: SidePipelineConfig;
  configB: SidePipelineConfig;
  onChangeA: (next: SidePipelineConfig) => void;
  onChangeB: (next: SidePipelineConfig) => void;
  readyIndexes: IndexJobStatus[];
  indexAId: string;
  indexBId: string;
  onIndexAChange: (id: string) => void;
  onIndexBChange: (id: string) => void;
  models: ModelCatalogItem[];
  modelA: string;
  modelB: string;
  judgeModel: string;
  runEval?: boolean;
  onModelAChange: (id: string) => void;
  onModelBChange: (id: string) => void;
  onJudgeModelChange: (id: string) => void;
  onRunEvalChange?: (next: boolean) => void;
  disabled?: boolean;
  pipelinePresets?: ConfigPreset[];
  authRole?: SessionRole;
  onPresetsChanged?: () => void;
  onClose: () => void;
}

export function PipelineConfigDrawer({
  mode,
  onModeChange,
  configA,
  configB,
  onChangeA,
  onChangeB,
  readyIndexes,
  indexAId,
  indexBId,
  onIndexAChange,
  onIndexBChange,
  models,
  modelA,
  modelB,
  judgeModel,
  runEval = true,
  onModelAChange,
  onModelBChange,
  onJudgeModelChange,
  onRunEvalChange,
  disabled = false,
  pipelinePresets = [],
  authRole = "demo",
  onPresetsChanged,
  onClose,
}: PipelineConfigDrawerProps) {
  const [showAdvanced, setShowAdvanced] = useState(false);
  const drawerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) {
        return;
      }
      if (
        drawerRef.current?.querySelector('[role="listbox"]') ||
        document.querySelector('[role="dialog"][aria-modal="true"]')
      ) {
        return;
      }
      onClose();
    }
    window.addEventListener("keydown", handleKeyDown, true);
    return () => window.removeEventListener("keydown", handleKeyDown, true);
  }, [onClose]);

  const indexA = readyIndexes.find((idx) => idx.id === indexAId);
  const indexB = readyIndexes.find((idx) => idx.id === indexBId);
  const canCompareStrategies = readyIndexes.length >= 2;
  const modeOptions = getArenaModeOptions(canCompareStrategies);

  const strategyCounts = new Map<string, number>();
  for (const idx of readyIndexes) {
    strategyCounts.set(idx.strategy, (strategyCounts.get(idx.strategy) ?? 0) + 1);
  }
  const duplicateStrategies = new Set<string>(
    Array.from(strategyCounts.entries())
      .filter(([, count]) => count > 1)
      .map(([strategy]) => strategy)
  );
  const modelASpec = models.find((m) => m.id === modelA);
  const modelBSpec = models.find((m) => m.id === modelB);
  const modelASupportsTemp = modelASpec?.supports_temperature ?? true;
  const modelBSupportsTemp = modelBSpec?.supports_temperature ?? true;
  const sharedIsParentChild = indexA?.strategy === "parent_child";
  const strategyIsParentChild =
    indexA?.strategy === "parent_child" || indexB?.strategy === "parent_child";

  const sharedTempSupported =
    mode === "model_comparison" ? modelASupportsTemp || modelBSupportsTemp : modelASupportsTemp;
  const sharedTempHelperText =
    mode === "model_comparison"
      ? !sharedTempSupported
        ? "Fixed by selected models"
        : !modelASupportsTemp || !modelBSupportsTemp
          ? "Fixed on one selected model"
          : undefined
      : !modelASupportsTemp
        ? "Fixed by selected model"
        : undefined;

  const cleanBaselineCfg = createCleanBaselineSideConfig();
  const defaultCfg = createSideConfig();
  const isCleanBaseline =
    areSideConfigsEqual(configA, cleanBaselineCfg) &&
    (mode !== "ablation" || areSideConfigsEqual(configB, cleanBaselineCfg));
  const isDefaults =
    areSideConfigsEqual(configA, defaultCfg) &&
    (mode !== "ablation" || areSideConfigsEqual(configB, defaultCfg));

  const ablationDiffs = mode === "ablation" ? describePipelineDiffs(configA, configB) : [];

  function handleSwapSides() {
    if (mode === "model_comparison") {
      const prevModelA = modelA;
      onModelAChange(modelB);
      onModelBChange(prevModelA);
      return;
    }
    if (mode === "strategy_comparison") {
      onIndexAChange(indexBId);
      onIndexBChange(indexAId);
      return;
    }
    const prevA = { ...configA };
    onChangeA({ ...configB });
    onChangeB(prevA);
  }

  return (
    <div
      ref={drawerRef}
      role="dialog"
      aria-label="Configure A / B Pipeline Settings"
      className="flex max-h-full flex-col rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] shadow-[var(--shadow-floating)]"
    >
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-t-2xl border-b border-[var(--border-subtle)] px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <SlidersHorizontal className="h-3.5 w-3.5 text-[var(--text-muted)]" />
          <span className="text-xs font-semibold uppercase tracking-wider text-[var(--text-primary)]">
            Configure A / B
          </span>
          <span
            className={`rounded-full px-2 py-0.5 font-sans text-[11px] font-medium ${
              isCleanBaseline
                ? "bg-[var(--status-success-soft)] text-[var(--status-success)]"
                : isDefaults
                  ? "bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)]"
                  : "bg-[var(--accent-soft)] text-[var(--accent-primary)]"
            }`}
          >
            {isCleanBaseline ? "Clean Baseline" : isDefaults ? "Defaults" : "Customized"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {mode === "ablation" && (
            <button
              type="button"
              disabled={disabled}
              onClick={() => onChangeB({ ...configA })}
              className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-xs font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Copy className="h-3 w-3" />
              <span>Copy A → B</span>
            </button>
          )}
          <button
            type="button"
            disabled={disabled}
            onClick={handleSwapSides}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-xs font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <ArrowLeftRight className="h-3 w-3" />
            <span>Swap A ↔ B</span>
          </button>
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content="Disable FlashRank reranking, Parent Hydration, Metadata Headers, and OR keyword fallback to benchmark a clean baseline."
          >
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                onChangeA(createCleanBaselineSideConfig());
                if (mode === "ablation") {
                  onChangeB(createCleanBaselineSideConfig());
                }
              }}
              className={`inline-flex cursor-pointer items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${
                isCleanBaseline
                  ? "bg-[var(--status-success-soft)] text-[var(--status-success)] ring-1 ring-[var(--status-success)]"
                  : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--status-success)] hover:bg-[var(--status-success-soft)]"
              }`}
            >
              <span>Clean Baseline</span>
            </button>
          </Tooltip>
          <button
            type="button"
            disabled={disabled}
            onClick={() => {
              onChangeA(createSideConfig());
              if (mode === "ablation") {
                onChangeB(createSideConfig());
              }
            }}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-xs font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RotateCcw className="h-3 w-3" />
            <span>Reset Defaults</span>
          </button>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-[var(--accent-primary)] px-2.5 py-1 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90"
          >
            <Check className="h-3.5 w-3.5" />
            <span>Done</span>
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto px-3.5 py-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2">
          <div
            role="group"
            aria-label="Comparison mode"
            className="inline-flex flex-wrap items-center rounded-lg bg-[var(--bg-surface-elevated)] p-0.5"
          >
            {modeOptions.map((option) => {
              const isActive = mode === option.id;
              return (
                <Tooltip
                  key={option.id}
                  align="left"
                  position="top"
                  focusable={false}
                  content={option.tooltip}
                >
                  <button
                    type="button"
                    disabled={disabled || option.modeDisabled}
                    aria-pressed={isActive}
                    onClick={() => onModeChange(option.id)}
                    className={`cursor-pointer rounded-md px-2.5 py-1 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${
                      isActive
                        ? "bg-[var(--bg-pane)] text-[var(--text-primary)] shadow-sm"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {option.label}
                  </button>
                </Tooltip>
              );
            })}
          </div>
        </div>

        <ModeSetupSection
          mode={mode}
          configA={configA}
          configB={configB}
          onChangeA={onChangeA}
          onChangeB={onChangeB}
          readyIndexes={readyIndexes}
          duplicateStrategies={duplicateStrategies}
          indexAId={indexAId}
          indexBId={indexBId}
          onIndexAChange={onIndexAChange}
          onIndexBChange={onIndexBChange}
          models={models}
          modelA={modelA}
          modelB={modelB}
          onModelAChange={onModelAChange}
          onModelBChange={onModelBChange}
          modelASupportsTemp={modelASupportsTemp}
          sharedTempSupported={sharedTempSupported}
          sharedTempHelperText={sharedTempHelperText}
          sharedIsParentChild={sharedIsParentChild}
          strategyIsParentChild={strategyIsParentChild}
          ablationDiffs={ablationDiffs}
          disabled={disabled}
          showAdvanced={showAdvanced}
          onToggleAdvanced={() => setShowAdvanced((prev) => !prev)}
          pipelinePresets={pipelinePresets}
          authRole={authRole}
          onPresetsChanged={onPresetsChanged}
        />
      </div>

      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-b-2xl border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          {onRunEvalChange && (
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Toggle automatic LLM-as-a-Judge evaluation after streaming. Turn Off for latency-only runs at lower API RPM."
            >
              <button
                type="button"
                role="switch"
                aria-checked={runEval}
                disabled={disabled}
                onClick={() => onRunEvalChange(!runEval)}
                className={`inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${
                  runEval
                    ? "border-[var(--border-strong)] bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-pane)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    runEval ? "bg-[var(--accent-primary)]" : "bg-[var(--text-muted)]"
                  }`}
                />
                <span>Run AI Judge: {runEval ? "On" : "Off"}</span>
              </button>
            </Tooltip>
          )}
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="The AI judge that grades both answers on accuracy, relevance, and how well they cite the document."
          >
            <span className="inline-flex shrink-0 cursor-help items-center gap-1.5 text-xs text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]">
              <Scale className="h-3.5 w-3.5 text-[var(--text-muted)]" />
              <span className="hidden sm:inline">AI Judge</span>
            </span>
          </Tooltip>
          <div className="min-w-[140px] flex-1 sm:w-56 sm:flex-none">
            <ModelSelect
              models={models}
              value={judgeModel}
              disabled={disabled || !runEval}
              accent="slate"
              size="sm"
              dropdownPosition="top"
              ariaLabel="Judge Model"
              onChange={onJudgeModelChange}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
