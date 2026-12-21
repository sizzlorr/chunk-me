import type { ChunkingConfig, EmbeddingProvider } from "../../../api/types";
import { ProviderIcon } from "../../center-pane/ModelSelect";
import { Tooltip } from "../../ui/Tooltip";
import type { EmbeddingProviderAvailability } from "./validation";

interface PreprocessingFieldsProps {
  config: ChunkingConfig;
  hasCleanedText: boolean;
  figureCount: number;
  onChange: (next: ChunkingConfig) => void;
}

export function PreprocessingFields({
  config,
  hasCleanedText,
  figureCount,
  onChange,
}: PreprocessingFieldsProps) {
  const hasFigures = figureCount > 0;
  return (
    <div className="space-y-1 py-1">
      <label className="flex w-fit cursor-pointer select-none items-center gap-2 text-xs text-slate-300">
        <input
          type="checkbox"
          checked={config.contextual_prefix ?? false}
          onChange={(event) => onChange({ ...config, contextual_prefix: event.target.checked })}
          className="rounded text-cyan-500"
        />
        <Tooltip
          align="left"
          position="top"
          focusable={false}
          content="Prepend filename & section header to each passage before indexing so search knows where every snippet came from."
        >
          <span className="cursor-help transition-colors hover:text-white">
            Contextual Prefix
          </span>
        </Tooltip>
      </label>

      <label
        className={`flex w-fit select-none items-center gap-2 text-xs ${
          hasCleanedText ? "cursor-pointer text-slate-300" : "cursor-not-allowed text-slate-500"
        }`}
      >
        <input
          type="checkbox"
          disabled={!hasCleanedText}
          checked={hasCleanedText ? (config.strip_headers_footers ?? false) : false}
          onChange={(event) =>
            onChange({ ...config, strip_headers_footers: event.target.checked })
          }
          className="rounded text-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
        />
        <Tooltip
          align="left"
          position="top"
          focusable={false}
          content={
            hasCleanedText
              ? "Index spatially cleaned PDF text with repeating margin headers/footers removed via 10-page DBSCAN."
              : "No repeating headers/footers detected in this document."
          }
        >
          <span
            className={
              hasCleanedText
                ? "cursor-help transition-colors hover:text-white"
                : "cursor-help transition-colors hover:text-slate-400"
            }
          >
            Strip Headers &amp; Footers
          </span>
        </Tooltip>
      </label>

      <label className="flex w-fit cursor-pointer select-none items-center gap-2 text-xs text-slate-300">
        <input
          type="checkbox"
          checked={config.normalize_dot_leaders ?? false}
          onChange={(event) =>
            onChange({ ...config, normalize_dot_leaders: event.target.checked })
          }
          className="rounded text-cyan-500"
        />
        <Tooltip
          align="left"
          position="top"
          focusable={false}
          content="Collapse PDF table dot-leader runs (. . . . .) into compact ' | ' delimiters before chunking."
        >
          <span className="cursor-help transition-colors hover:text-white">
            Normalize Dot Leaders
          </span>
        </Tooltip>
      </label>

      <label className="flex w-fit cursor-pointer select-none items-center gap-2 text-xs text-slate-300">
        <input
          type="checkbox"
          checked={(config.table_format ?? "markdown") === "key_value"}
          onChange={(event) =>
            onChange({
              ...config,
              table_format: event.target.checked ? "key_value" : "markdown",
            })
          }
          className="rounded text-cyan-500"
        />
        <Tooltip
          align="left"
          position="top"
          focusable={false}
          content="Stitch page-split Markdown tables, serialize rows as 'Table: <caption/section>' with '- Col: Val' lines, and split strictly on row boundaries."
        >
          <span className="cursor-help transition-colors hover:text-white">
            Compress Tables (Key-Value)
          </span>
        </Tooltip>
      </label>

      <label
        className={`flex w-fit select-none items-center gap-2 text-xs ${
          hasFigures ? "cursor-pointer text-slate-300" : "cursor-not-allowed text-slate-500"
        }`}
      >
        <input
          type="checkbox"
          disabled={!hasFigures}
          checked={hasFigures ? (config.include_figures ?? false) : false}
          onChange={(event) =>
            onChange({
              ...config,
              include_figures: event.target.checked,
            })
          }
          className="rounded text-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
        />
        <Tooltip
          align="left"
          position="top"
          focusable={false}
          content={
            hasFigures
              ? `Lazily caption ${figureCount} detected PDF diagram${figureCount === 1 ? "" : "s"} with Vision AI (cached by SHA-256 across re-indexes).`
              : "No diagrams or figures detected in this document."
          }
        >
          <span
            className={
              hasFigures
                ? "cursor-help transition-colors hover:text-white"
                : "cursor-help transition-colors hover:text-slate-400"
            }
          >
            Index Figures (Vision AI){hasFigures ? ` (${figureCount})` : ""}
          </span>
        </Tooltip>
      </label>
    </div>
  );
}

interface EmbeddingProviderSelectorProps {
  selectedProvider: EmbeddingProvider;
  providerAvailability: EmbeddingProviderAvailability;
  onSelect: (provider: EmbeddingProvider) => void;
}

export function EmbeddingProviderSelector({
  selectedProvider,
  providerAvailability,
  onSelect,
}: EmbeddingProviderSelectorProps) {
  return (
    <div className="space-y-1.5">
      <Tooltip
        align="left"
        position="top"
        focusable={false}
        content="Choose which 768-dim embedding provider indexes these chunks (and embeds queries when searching this strategy)."
      >
        <span className="cursor-help text-xs font-medium text-slate-400 transition-colors hover:text-slate-200">
          Embedding Model
        </span>
      </Tooltip>
      <div
        role="radiogroup"
        aria-label="Embedding Model Provider"
        className="grid grid-cols-2 gap-1.5"
      >
        {(
          [
            {
              id: "gemini" as const,
              name: "Gemini",
              subtitle: "gemini-embedding-001 · 768d",
              available: providerAvailability.gemini,
              activeCls: "border-cyan-500/60 bg-cyan-500/15 text-cyan-100 ring-1 ring-cyan-500/30",
            },
            {
              id: "openrouter" as const,
              name: "OpenRouter",
              subtitle: "text-embedding-3-small · 768d",
              available: providerAvailability.openrouter,
              activeCls:
                "border-violet-500/60 bg-violet-500/15 text-violet-100 ring-1 ring-violet-500/30",
            },
          ] as const
        ).map((option) => {
          const isSelected = selectedProvider === option.id;
          return (
            <button
              key={option.id}
              type="button"
              role="radio"
              aria-checked={isSelected}
              disabled={!option.available}
              onClick={() => onSelect(option.id)}
              className={`flex items-start gap-2 rounded-lg border px-2.5 py-1.5 text-left transition ${
                isSelected
                  ? option.activeCls
                  : option.available
                    ? "border-slate-800 bg-slate-950/80 text-slate-300 hover:border-slate-700 hover:text-slate-100"
                    : "cursor-not-allowed border-slate-800/60 bg-slate-950/40 text-slate-500 opacity-60"
              }`}
            >
              <span className="mt-0.5 shrink-0">
                <ProviderIcon provider={option.id} />
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-1 text-xs font-semibold">
                  <span className="truncate">{option.name}</span>
                  {!option.available && (
                    <span className="text-[10px] font-normal text-slate-500">(No key)</span>
                  )}
                </span>
                <span className="block truncate font-mono text-[10px] text-slate-400">
                  {option.subtitle}
                </span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
