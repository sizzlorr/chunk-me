import type {
  ConfigPreset,
  ModelCatalogItem,
  SessionRole,
  SidePipelineConfig,
} from "../../../api/types";
import { PresetBar } from "../../presets/PresetBar";
import { getSidePanelClasses } from "./FormPrimitives";
import { GenerationSettingsSection } from "./GenerationSettingsSection";
import {
  AdvancedSearchTuningSection,
  RetrievalSettingsSection,
} from "./RetrievalSettingsSection";

interface PipelineSettingsPanelProps {
  sideLabel?: string;
  accent: "cyan" | "indigo";
  config: SidePipelineConfig;
  otherConfig?: SidePipelineConfig;
  onChange: (next: SidePipelineConfig) => void;
  models: ModelCatalogItem[];
  isParentChild: boolean;
  modelSupportsTemp: boolean;
  tempHelperText?: string;
  disabled: boolean;
  showAdvanced: boolean;
  onToggleAdvanced: () => void;
  presets?: ConfigPreset[];
  authRole?: SessionRole;
  onPresetsChanged?: () => void;
}

export function PipelineSettingsPanel({
  sideLabel,
  accent,
  config,
  otherConfig,
  onChange,
  models,
  isParentChild,
  modelSupportsTemp,
  tempHelperText,
  disabled,
  showAdvanced,
  onToggleAdvanced,
  presets,
  authRole,
  onPresetsChanged,
}: PipelineSettingsPanelProps) {
  const { focusCls, badgeCls, headerRuleCls, inputCls, sectionCardCls } = getSidePanelClasses(
    accent,
    Boolean(sideLabel)
  );
  const dotCls = accent === "indigo" ? "bg-[var(--side-b)]" : "bg-[var(--side-a)]";

  return (
    <div className="space-y-2.5">
      {sideLabel && (
        <div className="flex items-center gap-2 px-0.5">
          <span
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-semibold ${badgeCls}`}
          >
            <span aria-hidden="true" className={`h-2 w-2 rounded-full ${dotCls}`} />
            {sideLabel}
          </span>
          <span aria-hidden="true" className={`h-px flex-1 ${headerRuleCls}`} />
        </div>
      )}

      {onPresetsChanged && (
        <PresetBar
          kind="pipeline"
          presets={presets ?? []}
          currentConfig={config}
          authRole={authRole ?? "demo"}
          label={sideLabel ? `${sideLabel} Presets` : "Pipeline Presets"}
          disabled={disabled}
          onApply={(preset) => onChange({ ...preset.config })}
          onPresetsChanged={onPresetsChanged}
        />
      )}

      <RetrievalSettingsSection
        sideLabel={sideLabel}
        accent={accent}
        config={config}
        otherConfig={otherConfig}
        onChange={onChange}
        models={models}
        isParentChild={isParentChild}
        disabled={disabled}
        focusCls={focusCls}
        inputCls={inputCls}
        sectionCardCls={sectionCardCls}
      />

      <GenerationSettingsSection
        sideLabel={sideLabel}
        accent={accent}
        config={config}
        otherConfig={otherConfig}
        onChange={onChange}
        modelSupportsTemp={modelSupportsTemp}
        tempHelperText={tempHelperText}
        disabled={disabled}
        focusCls={focusCls}
        inputCls={inputCls}
        sectionCardCls={sectionCardCls}
      />

      <AdvancedSearchTuningSection
        accent={accent}
        config={config}
        otherConfig={otherConfig}
        onChange={onChange}
        isParentChild={isParentChild}
        disabled={disabled}
        showAdvanced={showAdvanced}
        onToggleAdvanced={onToggleAdvanced}
        focusCls={focusCls}
        inputCls={inputCls}
        sectionCardCls={sectionCardCls}
      />
    </div>
  );
}
