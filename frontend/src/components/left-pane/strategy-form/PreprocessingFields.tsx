import { ChevronDown } from "lucide-react";
import type { ChunkingConfig, EmbeddingProvider } from "../../../api/types";
import { ProviderIcon } from "../../center-pane/ModelSelect";
import { Tooltip } from "../../ui/Tooltip";
import type { EmbeddingProviderAvailability } from "./validation";

interface PreprocessingFieldsProps {
  config: ChunkingConfig;
  hasCleanedText: boolean;
  figureCount: number;
  activeCount: number;
  expanded: boolean;
  onToggleExpanded: () => void;
  onChange: (next: ChunkingConfig) => void;
}

export function PreprocessingFields({
  config,
  hasCleanedText,
  figureCount,
  activeCount,
  expanded,
  onToggleExpanded,
  onChange,
}: PreprocessingFieldsProps) {
  const hasFigures = figureCount > 0;

  return (
    <div className="space-y-2 rounded-xl bg-[var(--bg-surface-elevated)] px-2.5 py-2">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={onToggleExpanded}
        className="flex w-full cursor-pointer items-center justify-between gap-2 text-left text-xs font-medium text-[var(--text-secondary)] transition hover:text-[var(--text-primary)]"
      >
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate">Optional Enhancements (off in baseline)</span>
          {activeCount > 0 && (
            <span className="inline-flex shrink-0 items-center rounded-full bg-[var(--accent-soft)] px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums text-[var(--accent-primary)]">
              {activeCount}
            </span>
          )}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform ${
            expanded ? "rotate-180" : ""
          }`}
        />
      </button>

      {expanded && (
        <div className="space-y-1.5 border-t border-[var(--border-subtle)] pt-2">
          <label className="flex w-fit cursor-pointer select-none items-center gap-2 text-xs text-[var(--text-secondary)]">
            <input
              type="checkbox"
              checked={config.contextual_prefix ?? false}
              onChange={(event) =>
                onChange({ ...config, contextual_prefix: event.target.checked })
              }
              className="rounded accent-[var(--accent-primary)]"
            />
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Prepend filename & section header to each passage before indexing so search knows where every snippet came from."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Contextual Prefix
              </span>
            </Tooltip>
          </label>

          <label
            className={`flex w-fit select-none items-center gap-2 text-xs ${
              hasCleanedText
                ? "cursor-pointer text-[var(--text-secondary)]"
                : "cursor-not-allowed text-[var(--text-muted)]"
            }`}
          >
            <input
              type="checkbox"
              disabled={!hasCleanedText}
              checked={hasCleanedText ? (config.strip_headers_footers ?? false) : false}
              onChange={(event) =>
                onChange({ ...config, strip_headers_footers: event.target.checked })
              }
              className="rounded accent-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-50"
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
                    ? "cursor-help transition-colors hover:text-[var(--text-primary)]"
                    : "cursor-help transition-colors hover:text-[var(--text-secondary)]"
                }
              >
                Strip Headers &amp; Footers
              </span>
            </Tooltip>
          </label>

          <label className="flex w-fit cursor-pointer select-none items-center gap-2 text-xs text-[var(--text-secondary)]">
            <input
              type="checkbox"
              checked={config.normalize_dot_leaders ?? false}
              onChange={(event) =>
                onChange({ ...config, normalize_dot_leaders: event.target.checked })
              }
              className="rounded accent-[var(--accent-primary)]"
            />
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Collapse PDF table dot-leader runs (. . . . .) into compact ' | ' delimiters before chunking."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Normalize Dot Leaders
              </span>
            </Tooltip>
          </label>

          <label className="flex w-fit cursor-pointer select-none items-center gap-2 text-xs text-[var(--text-secondary)]">
            <input
              type="checkbox"
              checked={(config.table_format ?? "markdown") === "key_value"}
              onChange={(event) =>
                onChange({
                  ...config,
                  table_format: event.target.checked ? "key_value" : "markdown",
                })
              }
              className="rounded accent-[var(--accent-primary)]"
            />
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Stitch page-split Markdown tables, serialize rows as 'Table: <caption/section>' with '- Col: Val' lines, and split strictly on row boundaries."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Compress Tables (Key-Value)
              </span>
            </Tooltip>
          </label>

          <label
            className={`flex w-fit select-none items-center gap-2 text-xs ${
              hasFigures
                ? "cursor-pointer text-[var(--text-secondary)]"
                : "cursor-not-allowed text-[var(--text-muted)]"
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
              className="rounded accent-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-50"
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
                    ? "cursor-help transition-colors hover:text-[var(--text-primary)]"
                    : "cursor-help transition-colors hover:text-[var(--text-secondary)]"
                }
              >
                Index Figures (Vision AI)
                {hasFigures ? (
                  <>
                    {" "}
                    (<span className="font-mono tabular-nums">{figureCount}</span>)
                  </>
                ) : (
                  ""
                )}
              </span>
            </Tooltip>
          </label>
        </div>
      )}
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
        <span className="cursor-help text-xs font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]">
          Embedding model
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
              activeCls:
                "border-[var(--side-a)] bg-[var(--side-a-soft)] text-[var(--text-primary)]",
            },
            {
              id: "openrouter" as const,
              name: "OpenRouter",
              subtitle: "text-embedding-3-small · 768d",
              available: providerAvailability.openrouter,
              activeCls:
                "border-[var(--side-b)] bg-[var(--side-b-soft)] text-[var(--text-primary)]",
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
              className={`flex cursor-pointer items-start gap-2 rounded-xl border px-2.5 py-1.5 text-left transition ${
                isSelected
                  ? option.activeCls
                  : option.available
                    ? "border-[var(--border-subtle)] bg-[var(--bg-pane)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                    : "cursor-not-allowed border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)] opacity-60"
              }`}
            >
              <span className="mt-0.5 shrink-0">
                <ProviderIcon provider={option.id} />
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-1 text-xs font-medium">
                  <span className="truncate">{option.name}</span>
                  {!option.available && (
                    <span className="text-[10px] font-normal text-[var(--text-muted)]">
                      (No key)
                    </span>
                  )}
                </span>
                <span className="block truncate font-mono text-[10px] text-[var(--text-muted)]">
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
