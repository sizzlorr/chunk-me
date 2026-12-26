import { AlertTriangle, ChevronDown } from "lucide-react";
import { useState } from "react";
import type { ContextOrder, SidePipelineConfig } from "../../../api/types";
import {
  GROUNDING_WARNING_HINT,
  MAX_CUSTOM_INSTRUCTIONS_CHARS,
} from "../../../utils/docInstructions";
import { Tooltip } from "../../ui/Tooltip";
import { CheckboxRow, diffRingClass, StyledSelect } from "./FormPrimitives";

interface GenerationSettingsSectionProps {
  sideLabel?: string;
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
  sideLabel,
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
  const [promptOpen, setPromptOpen] = useState(
    Boolean((config.custom_instructions ?? "").trim())
  );
  const diff = (changed: boolean) =>
    diffRingClass(Boolean(otherConfig && changed), accent) || "border-[var(--border-subtle)]";
  const useDocRules = config.use_custom_instructions ?? true;
  const otherUseDocRules = otherConfig ? (otherConfig.use_custom_instructions ?? true) : useDocRules;
  const promptOverride = config.custom_instructions ?? "";
  const otherPromptOverride = otherConfig?.custom_instructions ?? "";

  return (
    <>
      <div className={`space-y-2.5 ${sectionCardCls}`}>
        <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          Prompt &amp; Context
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Order in which retrieved passages are placed into the AI prompt."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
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

          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Optional token cap on retrieved context so strategies can be compared at equal context volume. Leave blank for no cap."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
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

        <div className="grid grid-cols-2 gap-2 border-t border-dashed border-[var(--border-subtle)] pt-2">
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

        <div className="space-y-2 border-t border-dashed border-[var(--border-subtle)] pt-2">
          <CheckboxRow
            label="Doc Rules (Instructions)"
            tooltip="Apply document-level custom instructions (or the side-specific override below) to generation and Judge grading."
            tooltipAlign="left"
            value={useDocRules}
            ariaLabel="Toggle Document Custom Instructions"
            disabled={disabled}
            accent={accent}
            highlighted={otherConfig !== undefined && useDocRules !== otherUseDocRules}
            onChange={(next) => onChange({ ...config, use_custom_instructions: next })}
          />

          {sideLabel && useDocRules && (
            <div className="space-y-1.5">
              <button
                type="button"
                aria-expanded={promptOpen}
                onClick={() => setPromptOpen((prev) => !prev)}
                className="flex w-full cursor-pointer items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1.5 text-[11px] font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
              >
                <span>
                  {sideLabel} Prompt Override
                  {promptOverride.trim() ? ` (${promptOverride.trim().length}c)` : " (optional)"}
                </span>
                <ChevronDown
                  className={`h-3.5 w-3.5 text-[var(--text-muted)] transition-transform ${
                    promptOpen ? "" : "-rotate-90"
                  }`}
                />
              </button>

              {promptOpen && (
                <div className="space-y-1.5">
                  <textarea
                    rows={3}
                    maxLength={MAX_CUSTOM_INSTRUCTIONS_CHARS}
                    disabled={disabled}
                    value={promptOverride}
                    onChange={(event) =>
                      onChange({
                        ...config,
                        custom_instructions: event.target.value || null,
                      })
                    }
                    placeholder="Leave blank to inherit shared Document Instructions."
                    aria-label={`${sideLabel} custom instructions override`}
                    className={`w-full resize-y rounded-lg border bg-[var(--bg-pane)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none disabled:opacity-50 ${diff(
                      otherConfig !== undefined &&
                        promptOverride.trim() !== otherPromptOverride.trim()
                    )}`}
                  />
                  <div className="flex items-start gap-1.5 rounded-lg bg-[var(--status-warning-soft)] px-2.5 py-1.5 text-[10px] leading-snug text-[var(--status-warning)]">
                    <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                    <span>{GROUNDING_WARNING_HINT}</span>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className={`space-y-2.5 ${sectionCardCls}`}>
        <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          Generation
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Controls answer creativity (0.0 = focused & deterministic, higher = more varied)."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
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
            {tempHelperText && (
              <p className="text-[10px] text-[var(--status-warning)]">{tempHelperText}</p>
            )}
          </label>

          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Maximum length of the AI's reply in tokens (64–8192)."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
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
