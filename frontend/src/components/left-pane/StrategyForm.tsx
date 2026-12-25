import { ChevronDown, Loader2, Play } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import type {
  ChunkingConfig,
  ChunkingStrategy,
  ConfigPreset,
  EmbeddingProvider,
  SessionRole,
} from "../../api/types";
import { PresetBar } from "../presets/PresetBar";
import { Tooltip } from "../ui/Tooltip";
import { EmbeddingProviderSelector, PreprocessingFields } from "./strategy-form/PreprocessingFields";
import {
  StrategyAdvancedFields,
  StrategySpecificFields,
} from "./strategy-form/StrategySpecificFields";
import {
  DEFAULT_CONFIGS,
  DEFAULT_RECURSIVE_SEPARATORS,
  validateConfig,
  type EmbeddingProviderAvailability,
} from "./strategy-form/validation";

export type { EmbeddingProviderAvailability };

function countActiveEnhancements(
  config: ChunkingConfig,
  hasCleanedText: boolean,
  figureCount: number
): number {
  let count = 0;
  if (config.contextual_prefix) count += 1;
  if (hasCleanedText && config.strip_headers_footers) count += 1;
  if (config.normalize_dot_leaders) count += 1;
  if ((config.table_format ?? "markdown") === "key_value") count += 1;
  if (figureCount > 0 && config.include_figures) count += 1;
  return count;
}

interface StrategyFormProps {
  initialConfig: ChunkingConfig;
  initialName?: string;
  submitLabel: string;
  submitting: boolean;
  cancelling?: boolean;
  hasCleanedText?: boolean;
  figureCount?: number;
  providerAvailability?: EmbeddingProviderAvailability;
  presets?: ConfigPreset[];
  authRole?: SessionRole;
  onPresetsChanged?: () => void;
  onSubmit: (config: ChunkingConfig, name: string | null) => void;
  onCancel?: () => void;
}

export function StrategyForm({
  initialConfig,
  initialName = "",
  submitLabel,
  submitting,
  cancelling = false,
  hasCleanedText = false,
  figureCount = 0,
  providerAvailability = { gemini: true, openrouter: true },
  presets = [],
  authRole = "demo",
  onPresetsChanged,
  onSubmit,
  onCancel,
}: StrategyFormProps) {
  const [strategyName, setStrategyName] = useState(initialName);
  const [config, setConfig] = useState<ChunkingConfig>(() => ({
    ...initialConfig,
    embedding_provider: initialConfig.embedding_provider ?? "gemini",
    strip_headers_footers: hasCleanedText ? (initialConfig.strip_headers_footers ?? false) : false,
    normalize_dot_leaders: initialConfig.normalize_dot_leaders ?? false,
    table_format: initialConfig.table_format ?? "markdown",
    include_figures: figureCount > 0 ? (initialConfig.include_figures ?? false) : false,
  }));
  const [showEnhancements, setShowEnhancements] = useState<boolean>(
    () => countActiveEnhancements(initialConfig, hasCleanedText, figureCount) > 0
  );
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [separatorsText, setSeparatorsText] = useState(() =>
    initialConfig.strategy === "recursive"
      ? JSON.stringify(initialConfig.separators)
      : JSON.stringify(DEFAULT_RECURSIVE_SEPARATORS)
  );
  const [separatorsError, setSeparatorsError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setStrategyName(initialName);
    const nextConfig: ChunkingConfig = {
      ...initialConfig,
      embedding_provider: initialConfig.embedding_provider ?? "gemini",
      strip_headers_footers: hasCleanedText ? (initialConfig.strip_headers_footers ?? false) : false,
      normalize_dot_leaders: initialConfig.normalize_dot_leaders ?? false,
      table_format: initialConfig.table_format ?? "markdown",
      include_figures: figureCount > 0 ? (initialConfig.include_figures ?? false) : false,
    };
    setConfig(nextConfig);
    if (countActiveEnhancements(nextConfig, hasCleanedText, figureCount) > 0) {
      setShowEnhancements(true);
    }
    if (initialConfig.strategy === "recursive") {
      setSeparatorsText(JSON.stringify(initialConfig.separators));
    } else {
      setSeparatorsText(JSON.stringify(DEFAULT_RECURSIVE_SEPARATORS));
    }
    setSeparatorsError(null);
    setError(null);
  }, [figureCount, hasCleanedText, initialConfig, initialName]);

  function handleApplyPreset(preset: ConfigPreset) {
    if (preset.kind !== "chunking") {
      return;
    }
    const presetConfig = preset.config;
    const requestedProvider: EmbeddingProvider = presetConfig.embedding_provider ?? "gemini";
    let resolvedProvider: EmbeddingProvider = requestedProvider;
    let fallbackNotice: string | null = null;
    if (!providerAvailability[requestedProvider]) {
      if (providerAvailability.gemini) {
        resolvedProvider = "gemini";
      } else if (providerAvailability.openrouter) {
        resolvedProvider = "openrouter";
      }
      if (resolvedProvider !== requestedProvider) {
        fallbackNotice = `Preset requested ${requestedProvider} embeddings (unavailable here); switched to ${resolvedProvider}.`;
      }
    }
    const nextConfig: ChunkingConfig = {
      ...presetConfig,
      embedding_provider: resolvedProvider,
      strip_headers_footers: hasCleanedText
        ? (presetConfig.strip_headers_footers ?? false)
        : false,
      normalize_dot_leaders: presetConfig.normalize_dot_leaders ?? false,
      table_format: presetConfig.table_format ?? "markdown",
      include_figures: figureCount > 0 ? (presetConfig.include_figures ?? false) : false,
    };
    setConfig(nextConfig);
    setStrategyName(preset.name.slice(0, 120));
    if (countActiveEnhancements(nextConfig, hasCleanedText, figureCount) > 0) {
      setShowEnhancements(true);
    }
    if (nextConfig.strategy === "recursive") {
      setSeparatorsText(JSON.stringify(nextConfig.separators));
    } else {
      setSeparatorsText(JSON.stringify(DEFAULT_RECURSIVE_SEPARATORS));
    }
    setSeparatorsError(null);
    setError(fallbackNotice);
  }

  function handleStrategyChange(nextStrategy: ChunkingStrategy) {
    if (nextStrategy === config.strategy) {
      return;
    }
    const activeProvider = config.embedding_provider ?? "gemini";
    const activeStripHeaders = hasCleanedText ? (config.strip_headers_footers ?? false) : false;
    const activeNormalizeDotLeaders = config.normalize_dot_leaders ?? false;
    const activeTableFormat = config.table_format ?? "markdown";
    const activeIncludeFigures = figureCount > 0 ? (config.include_figures ?? false) : false;
    const baseNext =
      nextStrategy === initialConfig.strategy
        ? initialConfig
        : structuredClone(DEFAULT_CONFIGS[nextStrategy]);
    if (baseNext.strategy === "recursive") {
      setSeparatorsText(JSON.stringify(baseNext.separators));
    } else {
      setSeparatorsText(JSON.stringify(DEFAULT_RECURSIVE_SEPARATORS));
    }
    setSeparatorsError(null);
    setConfig({
      ...baseNext,
      embedding_provider: activeProvider,
      strip_headers_footers: activeStripHeaders,
      normalize_dot_leaders: activeNormalizeDotLeaders,
      table_format: activeTableFormat,
      include_figures: activeIncludeFigures,
    });
    setError(null);
  }

  const selectedEmbeddingProvider: EmbeddingProvider = config.embedding_provider ?? "gemini";
  const activeEnhancementCount = countActiveEnhancements(config, hasCleanedText, figureCount);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (config.strategy === "recursive" && separatorsError) {
      setError(separatorsError);
      return;
    }
    const validationError = validateConfig(config);
    if (validationError) {
      setError(validationError);
      return;
    }
    setError(null);
    const cleanedName = strategyName.trim() ? strategyName.trim().slice(0, 120) : null;
    onSubmit(config, cleanedName);
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      {onPresetsChanged && (
        <PresetBar
          kind="chunking"
          presets={presets}
          currentConfig={config}
          authRole={authRole}
          label="Presets"
          disabled={submitting}
          onApply={handleApplyPreset}
          onPresetsChanged={onPresetsChanged}
        />
      )}

      <div>
        <label
          htmlFor="strategy-name-input"
          className="mb-1 block text-xs font-medium text-[var(--text-secondary)]"
        >
          Strategy name <span className="font-normal text-[var(--text-muted)]">(optional)</span>
        </label>
        <input
          id="strategy-name-input"
          type="text"
          maxLength={120}
          value={strategyName}
          onChange={(event) => setStrategyName(event.target.value)}
          placeholder="Defaults to strategy type"
          className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1.5 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none"
        />
      </div>

      <div>
        <label
          htmlFor="strategy-select"
          className="mb-1 block text-xs font-medium text-[var(--text-secondary)]"
        >
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="How your document is broken into smaller passages so the AI can search and reference it."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Chunking strategy
            </span>
          </Tooltip>
        </label>
        <div className="relative">
          <select
            id="strategy-select"
            value={config.strategy}
            onChange={(event) => handleStrategyChange(event.target.value as ChunkingStrategy)}
            className="w-full appearance-none rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] py-2 pl-2.5 pr-8 text-sm text-[var(--text-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
          >
            <option value="recursive">Recursive (Token-Bounded)</option>
            <option value="parent_child">Parent-Child Hydration</option>
            <option value="markdown">Markdown Header Hierarchy</option>
            <option value="semantic">Semantic Breakpoints</option>
          </select>
          <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
        </div>
      </div>

      <StrategySpecificFields config={config} onChange={setConfig} />
      <PreprocessingFields
        config={config}
        hasCleanedText={hasCleanedText}
        figureCount={figureCount}
        activeCount={activeEnhancementCount}
        expanded={showEnhancements}
        onToggleExpanded={() => setShowEnhancements((prev) => !prev)}
        onChange={setConfig}
      />
      <StrategyAdvancedFields
        config={config}
        showAdvanced={showAdvanced}
        onToggleAdvanced={() => setShowAdvanced((prev) => !prev)}
        separatorsText={separatorsText}
        separatorsError={separatorsError}
        onSeparatorsTextChange={setSeparatorsText}
        onSeparatorsErrorChange={setSeparatorsError}
        onChange={setConfig}
      />
      <EmbeddingProviderSelector
        selectedProvider={selectedEmbeddingProvider}
        providerAvailability={providerAvailability}
        onSelect={(provider) => setConfig({ ...config, embedding_provider: provider })}
      />

      {error && (
        <div
          role="alert"
          className="rounded-xl bg-[var(--status-danger-soft)] px-2.5 py-1.5 text-xs text-[var(--status-danger)]"
        >
          {error}
        </div>
      )}

      <div className="flex items-center gap-2 pt-0.5">
        <button
          type="submit"
          disabled={submitting || cancelling}
          className="inline-flex flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-full bg-[var(--accent-primary)] px-3.5 py-2 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:opacity-60"
        >
          {submitting ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span>Submitting...</span>
            </>
          ) : (
            <>
              <Play className="h-3.5 w-3.5" />
              <span>{submitLabel}</span>
            </>
          )}
        </button>
        {onCancel && (
          <button
            type="button"
            disabled={submitting || cancelling}
            onClick={onCancel}
            className="cursor-pointer rounded-full bg-[var(--bg-surface-elevated)] px-3.5 py-2 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-60"
          >
            {cancelling ? "Cancelling..." : "Cancel"}
          </button>
        )}
      </div>
    </form>
  );
}
