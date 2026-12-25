import { Lock } from "lucide-react";
import type {
  ArenaMode,
  ConfigPreset,
  IndexJobStatus,
  ModelCatalogItem,
  SessionRole,
  SidePipelineConfig,
} from "../../../api/types";
import { ModelSelect } from "../ModelSelect";
import { formatIndexOption, StyledSelect } from "./FormPrimitives";
import { PipelineSettingsPanel } from "./PipelineSettingsPanel";

interface ModeSetupSectionProps {
  mode: ArenaMode;
  configA: SidePipelineConfig;
  configB: SidePipelineConfig;
  onChangeA: (next: SidePipelineConfig) => void;
  onChangeB: (next: SidePipelineConfig) => void;
  readyIndexes: IndexJobStatus[];
  duplicateStrategies: Set<string>;
  indexAId: string;
  indexBId: string;
  onIndexAChange: (id: string) => void;
  onIndexBChange: (id: string) => void;
  models: ModelCatalogItem[];
  modelA: string;
  modelB: string;
  onModelAChange: (id: string) => void;
  onModelBChange: (id: string) => void;
  modelASupportsTemp: boolean;
  sharedTempSupported: boolean;
  sharedTempHelperText?: string;
  sharedIsParentChild: boolean;
  strategyIsParentChild: boolean;
  ablationDiffs: string[];
  disabled: boolean;
  showAdvanced: boolean;
  onToggleAdvanced: () => void;
  pipelinePresets: ConfigPreset[];
  authRole: SessionRole;
  onPresetsChanged?: () => void;
}

export function ModeSetupSection({
  mode,
  configA,
  configB,
  onChangeA,
  onChangeB,
  readyIndexes,
  duplicateStrategies,
  indexAId,
  indexBId,
  onIndexAChange,
  onIndexBChange,
  models,
  modelA,
  modelB,
  onModelAChange,
  onModelBChange,
  modelASupportsTemp,
  sharedTempSupported,
  sharedTempHelperText,
  sharedIsParentChild,
  strategyIsParentChild,
  ablationDiffs,
  disabled,
  showAdvanced,
  onToggleAdvanced,
  pipelinePresets,
  authRole,
  onPresetsChanged,
}: ModeSetupSectionProps) {
  if (mode === "ablation") {
    return (
      <>
        <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            <Lock className="h-3 w-3 text-[var(--text-muted)]" />
            <span>Shared Baseline — held constant across Side A &amp; B</span>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div className="space-y-1 text-xs text-[var(--text-secondary)]">
              <span className="block">Shared Model</span>
              <ModelSelect
                models={models}
                value={modelA}
                disabled={disabled}
                accent="cyan"
                size="sm"
                ariaLabel="Shared Model"
                onChange={onModelAChange}
              />
            </div>

            <label className="space-y-1 text-xs text-[var(--text-secondary)]">
              <span className="block">Shared Chunking Index</span>
              <StyledSelect
                focusCls="focus:border-[var(--border-strong)]"
                value={indexAId}
                disabled={disabled || readyIndexes.length === 0}
                aria-label="Shared Chunking Index"
                onChange={(event) => onIndexAChange(event.target.value)}
              >
                {readyIndexes.length === 0 ? (
                  <option value="">No ready indexes</option>
                ) : (
                  readyIndexes.map((idx) => (
                    <option key={idx.id} value={idx.id}>
                      {formatIndexOption(idx, duplicateStrategies.has(idx.strategy))}
                    </option>
                  ))
                )}
              </StyledSelect>
            </label>
          </div>
        </div>

        <div className="flex h-10 items-center gap-1.5 overflow-x-auto whitespace-nowrap rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 text-[11px]">
          <span className="shrink-0 font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            Active A vs B Diff:
          </span>
          {ablationDiffs.length > 0 ? (
            ablationDiffs.map((diffLabel) => (
              <span
                key={diffLabel}
                className="inline-flex h-[22px] shrink-0 items-center rounded-full bg-[var(--accent-soft)] px-2 font-sans text-[11px] leading-none text-[var(--accent-primary)]"
              >
                {diffLabel}
              </span>
            ))
          ) : (
            <span className="truncate text-[var(--text-muted)]">
              Identical — change any setting below to compare.
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
          <PipelineSettingsPanel
            sideLabel="Side A"
            accent="cyan"
            config={configA}
            otherConfig={configB}
            onChange={onChangeA}
            models={models}
            isParentChild={sharedIsParentChild}
            modelSupportsTemp={modelASupportsTemp}
            tempHelperText={sharedTempHelperText}
            disabled={disabled}
            showAdvanced={showAdvanced}
            onToggleAdvanced={onToggleAdvanced}
            presets={pipelinePresets}
            authRole={authRole}
            onPresetsChanged={onPresetsChanged}
          />
          <PipelineSettingsPanel
            sideLabel="Side B"
            accent="indigo"
            config={configB}
            otherConfig={configA}
            onChange={onChangeB}
            models={models}
            isParentChild={sharedIsParentChild}
            modelSupportsTemp={modelASupportsTemp}
            tempHelperText={sharedTempHelperText}
            disabled={disabled}
            showAdvanced={showAdvanced}
            onToggleAdvanced={onToggleAdvanced}
            presets={pipelinePresets}
            authRole={authRole}
            onPresetsChanged={onPresetsChanged}
          />
        </div>
      </>
    );
  }

  if (mode === "model_comparison") {
    return (
      <>
        <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
          <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
            <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-1.5">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--side-a-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--side-a)]">
                <span aria-hidden="true" className="h-2 w-2 rounded-full bg-[var(--side-a)]" />
                Side A
              </span>
            </div>
            <div className="space-y-1 text-xs text-[var(--text-secondary)]">
              <span className="block">Model A</span>
              <ModelSelect
                models={models}
                value={modelA}
                disabled={disabled}
                accent="cyan"
                size="sm"
                ariaLabel="Side A Model"
                onChange={onModelAChange}
              />
            </div>
          </div>

          <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
            <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-1.5">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--side-b-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--side-b)]">
                <span aria-hidden="true" className="h-2 w-2 rounded-full bg-[var(--side-b)]" />
                Side B
              </span>
            </div>
            <div className="space-y-1 text-xs text-[var(--text-secondary)]">
              <span className="block">Model B</span>
              <ModelSelect
                models={models}
                value={modelB}
                disabled={disabled}
                accent="indigo"
                size="sm"
                ariaLabel="Side B Model"
                onChange={onModelBChange}
              />
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 px-0.5 pt-0.5">
          <div className="inline-flex shrink-0 items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            <Lock className="h-3 w-3" />
            <span>Shared Baseline &amp; Pipeline Settings</span>
          </div>
          <span aria-hidden="true" className="h-px flex-1 bg-[var(--border-subtle)]" />
        </div>

        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
          <label className="block space-y-1 text-xs text-[var(--text-secondary)]">
            <span className="block">Shared Chunking Index</span>
            <StyledSelect
              focusCls="focus:border-[var(--border-strong)]"
              value={indexAId}
              disabled={disabled || readyIndexes.length === 0}
              aria-label="Shared Chunking Index"
              onChange={(event) => onIndexAChange(event.target.value)}
            >
              {readyIndexes.length === 0 ? (
                <option value="">No ready indexes</option>
              ) : (
                readyIndexes.map((idx) => (
                  <option key={idx.id} value={idx.id}>
                    {formatIndexOption(idx, duplicateStrategies.has(idx.strategy))}
                  </option>
                ))
              )}
            </StyledSelect>
          </label>
        </div>

        <PipelineSettingsPanel
          accent="cyan"
          config={configA}
          onChange={onChangeA}
          models={models}
          isParentChild={sharedIsParentChild}
          modelSupportsTemp={sharedTempSupported}
          tempHelperText={sharedTempHelperText}
          disabled={disabled}
          showAdvanced={showAdvanced}
          onToggleAdvanced={onToggleAdvanced}
          presets={pipelinePresets}
          authRole={authRole}
          onPresetsChanged={onPresetsChanged}
        />
      </>
    );
  }

  return (
    <>
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
          <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-1.5">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--side-a-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--side-a)]">
              <span aria-hidden="true" className="h-2 w-2 rounded-full bg-[var(--side-a)]" />
              Side A
            </span>
          </div>
          <label className="block space-y-1 text-xs text-[var(--text-secondary)]">
            <span className="block">Chunking Index A</span>
            <StyledSelect
              focusCls="focus:border-[var(--side-a)]"
              value={indexAId}
              disabled={disabled || readyIndexes.length === 0}
              aria-label="Side A Chunking Index"
              onChange={(event) => onIndexAChange(event.target.value)}
            >
              {readyIndexes.length === 0 ? (
                <option value="">No ready indexes</option>
              ) : (
                readyIndexes.map((idx) => (
                  <option key={idx.id} value={idx.id}>
                    {formatIndexOption(idx, duplicateStrategies.has(idx.strategy))}
                  </option>
                ))
              )}
            </StyledSelect>
          </label>
        </div>

        <div className="space-y-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
          <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-1.5">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--side-b-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--side-b)]">
              <span aria-hidden="true" className="h-2 w-2 rounded-full bg-[var(--side-b)]" />
              Side B
            </span>
          </div>
          <label className="block space-y-1 text-xs text-[var(--text-secondary)]">
            <span className="block">Chunking Index B</span>
            <StyledSelect
              focusCls="focus:border-[var(--side-b)]"
              value={indexBId}
              disabled={disabled || readyIndexes.length === 0}
              aria-label="Side B Chunking Index"
              onChange={(event) => onIndexBChange(event.target.value)}
            >
              {readyIndexes.length === 0 ? (
                <option value="">No ready indexes</option>
              ) : (
                readyIndexes.map((idx) => (
                  <option key={idx.id} value={idx.id}>
                    {formatIndexOption(idx, duplicateStrategies.has(idx.strategy))}
                  </option>
                ))
              )}
            </StyledSelect>
          </label>
        </div>
      </div>

      <div className="flex items-center gap-2 px-0.5 pt-0.5">
        <div className="inline-flex shrink-0 items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          <Lock className="h-3 w-3" />
          <span>Shared Baseline &amp; Pipeline Settings</span>
        </div>
        <span aria-hidden="true" className="h-px flex-1 bg-[var(--border-subtle)]" />
      </div>

      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
        <div className="space-y-1 text-xs text-[var(--text-secondary)]">
          <span className="block">Shared Model</span>
          <ModelSelect
            models={models}
            value={modelA}
            disabled={disabled}
            accent="cyan"
            size="sm"
            ariaLabel="Shared Model"
            onChange={onModelAChange}
          />
        </div>
      </div>

      <PipelineSettingsPanel
        accent="cyan"
        config={configA}
        onChange={onChangeA}
        models={models}
        isParentChild={strategyIsParentChild}
        modelSupportsTemp={modelASupportsTemp}
        tempHelperText={sharedTempHelperText}
        disabled={disabled}
        showAdvanced={showAdvanced}
        onToggleAdvanced={onToggleAdvanced}
        presets={pipelinePresets}
        authRole={authRole}
        onPresetsChanged={onPresetsChanged}
      />
    </>
  );
}
