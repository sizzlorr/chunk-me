import type { ContextOrder, SidePipelineConfig } from "../../../api/types";
import { Tooltip } from "../../ui/Tooltip";
import { CheckboxRow, diffRingClass, StyledSelect } from "./FormPrimitives";

interface GenerationSettingsSectionProps {
  accent: "cyan" | "indigo";
  config: SidePipelineConfig;
  otherConfig?: SidePipelineConfig;
  onChange: (next: SidePipelineConfig) => void;
  modelSupportsTemp: boolean;
  tempHelperText?: string;
  disabled: boolean;
  focusCls: string;
  inputCls: string;
  sectionCardCls: string;
}

export function GenerationSettingsSection({
  accent,
  config,
  otherConfig,
  onChange,
  modelSupportsTemp,
  tempHelperText,
  disabled,
  focusCls,
  inputCls,
  sectionCardCls,
}: GenerationSettingsSectionProps) {
  const diff = (changed: boolean) =>
    diffRingClass(Boolean(otherConfig && changed), accent) || "border-slate-800";

  return (
    <>
      <div className={`space-y-2.5 ${sectionCardCls}`}>
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Prompt &amp; Context
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Order in which retrieved passages are placed into the AI prompt."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Context Order
              </span>
            </Tooltip>
            <StyledSelect
              focusCls={focusCls}
              diffCls={diff(
                otherConfig !== undefined && config.context_order !== otherConfig.context_order
              )}
              value={config.context_order}
              disabled={disabled}
              onChange={(event) =>
                onChange({ ...config, context_order: event.target.value as ContextOrder })
              }
            >
              <option value="relevance">Relevance</option>
              <option value="document_order">Doc Order</option>
              <option value="lost_in_middle">Lost-in-Mid</option>
            </StyledSelect>
          </label>

          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Optional token cap on retrieved context so strategies can be compared at equal context volume. Leave blank for no cap."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Max Context Tokens
              </span>
            </Tooltip>
            <input
              type="number"
              min={64}
              max={128000}
              placeholder="No cap"
              disabled={disabled}
              value={config.max_context_tokens ?? ""}
              onChange={(event) => {
                const raw = event.target.value.trim();
                if (raw === "") {
                  onChange({ ...config, max_context_tokens: null });
                } else {
                  const n = Number(raw);
                  onChange({
                    ...config,
                    max_context_tokens: Number.isFinite(n)
                      ? Math.max(64, Math.min(128000, n))
                      : null,
                  });
                }
              }}
              className={`${inputCls} ${diff(
                otherConfig !== undefined &&
                  config.max_context_tokens !== otherConfig.max_context_tokens
              )}`}
            />
          </label>
        </div>

        <div className="grid grid-cols-2 gap-2 border-t border-dashed border-slate-800/90 pt-2">
          <CheckboxRow
            label="Strict Citations"
            tooltip="Require inline [1] citations on every claim. Turn off to let the model write freely without citation markers."
            tooltipAlign="left"
            value={config.strict_citations}
            ariaLabel="Toggle Strict Citations"
            disabled={disabled}
            accent={accent}
            highlighted={
              otherConfig !== undefined && config.strict_citations !== otherConfig.strict_citations
            }
            onChange={(next) => onChange({ ...config, strict_citations: next })}
          />
          <CheckboxRow
            label="Metadata Headers"
            tooltip="Show Page and Section labels above each passage in the prompt."
            tooltipAlign="right"
            value={config.include_metadata_headers}
            ariaLabel="Toggle Metadata Headers"
            disabled={disabled}
            accent={accent}
            highlighted={
              otherConfig !== undefined &&
              config.include_metadata_headers !== otherConfig.include_metadata_headers
            }
            onChange={(next) => onChange({ ...config, include_metadata_headers: next })}
          />
        </div>
      </div>

      <div className={`space-y-2.5 ${sectionCardCls}`}>
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Generation
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Controls answer creativity (0.0 = focused & deterministic, higher = more varied)."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Temperature
              </span>
            </Tooltip>
            <input
              type="number"
              step="0.1"
              min={0}
              max={1.5}
              disabled={disabled || !modelSupportsTemp}
              value={config.temperature}
              onChange={(event) => {
                const n = Number(event.target.value);
                onChange({
                  ...config,
                  temperature: Number.isFinite(n) ? Math.max(0, Math.min(1.5, n)) : 0.2,
                });
              }}
              className={`${inputCls} ${diff(
                otherConfig !== undefined && config.temperature !== otherConfig.temperature
              )}`}
            />
            {tempHelperText && <p className="text-[10px] text-amber-300/80">{tempHelperText}</p>}
          </label>

          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Maximum length of the AI's reply in tokens (64–8192)."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Max Tokens
              </span>
            </Tooltip>
            <input
              type="number"
              min={64}
              max={8192}
              step={64}
              disabled={disabled}
              value={config.max_tokens}
              onChange={(event) => {
                const n = Number(event.target.value);
                onChange({
                  ...config,
                  max_tokens: Number.isFinite(n) ? Math.max(64, Math.min(8192, n)) : 2048,
                });
              }}
              className={`${inputCls} ${diff(
                otherConfig !== undefined && config.max_tokens !== otherConfig.max_tokens
              )}`}
            />
          </label>
        </div>
      </div>
    </>
  );
}
