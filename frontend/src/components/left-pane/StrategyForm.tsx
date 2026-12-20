import { ChevronDown, Loader2, Play } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import type {
  ChunkingConfig,
  ChunkingStrategy,
  ConfigPreset,
  EmbeddingProvider,
  SessionRole,
} from "../../api/types";
import { ProviderIcon } from "../center-pane/ModelSelect";
import { PresetBar } from "../presets/PresetBar";
import { Tooltip } from "../ui/Tooltip";

export interface EmbeddingProviderAvailability {
  gemini: boolean;
  openrouter: boolean;
}

interface StrategyFormProps {
  initialConfig: ChunkingConfig;
  initialName?: string;
  submitLabel: string;
  submitting: boolean;
  hasCleanedText?: boolean;
  providerAvailability?: EmbeddingProviderAvailability;
  presets?: ConfigPreset[];
  authRole?: SessionRole;
  onPresetsChanged?: () => void;
  onSubmit: (config: ChunkingConfig, name: string | null) => void;
  onCancel?: () => void;
}

const DEFAULT_RECURSIVE_SEPARATORS = ["\n\n", "\n", ". ", " ", ""];

const DEFAULT_CONFIGS: Record<ChunkingStrategy, ChunkingConfig> = {
  recursive: {
    strategy: "recursive",
    chunk_size: 512,
    chunk_overlap: 64,
    separators: [...DEFAULT_RECURSIVE_SEPARATORS],
    contextual_prefix: false,
  },
  parent_child: {
    strategy: "parent_child",
    parent_chunk_size: 1200,
    parent_overlap: 0,
    child_chunk_size: 256,
    child_overlap: 32,
    contextual_prefix: false,
  },
  semantic: {
    strategy: "semantic",
    breakpoint_threshold: 0.75,
    min_chunk_size: 128,
    max_chunk_size: null,
    probe_window_threshold: null,
    probe_window_tokens: null,
    chunk_overlap: null,
    contextual_prefix: false,
  },
  markdown: {
    strategy: "markdown",
    headers_to_split_on: ["#", "##", "###"],
    max_chunk_size: 800,
    chunk_overlap: null,
    strip_headers: false,
    repeat_section_header: false,
    contextual_prefix: false,
  },
};

const ATX_HEADER_OPTIONS = ["#", "##", "###", "####", "#####", "######"];

function parseSeparatorsInput(raw: string): string[] | null {
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed) || parsed.length === 0) {
      return null;
    }
    if (!parsed.every((item): item is string => typeof item === "string")) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function validateConfig(config: ChunkingConfig): string | null {
  switch (config.strategy) {
    case "recursive":
      if (config.chunk_size < 32 || config.chunk_size > 8192) {
        return "chunk_size must be between 32 and 8192 tokens.";
      }
      if (config.chunk_overlap < 0 || config.chunk_overlap >= config.chunk_size) {
        return "chunk_overlap must be >= 0 and strictly less than chunk_size.";
      }
      if (config.separators.length === 0) {
        return "separators must contain at least one separator string.";
      }
      return null;
    case "parent_child":
      if ((config.parent_overlap ?? 0) < 0 || (config.parent_overlap ?? 0) >= config.parent_chunk_size) {
        return "parent_overlap must be >= 0 and strictly less than parent_chunk_size.";
      }
      if (config.child_overlap < 0 || config.child_overlap >= config.child_chunk_size) {
        return "child_overlap must be strictly less than child_chunk_size.";
      }
      if (config.child_chunk_size >= config.parent_chunk_size) {
        return "child_chunk_size must be strictly less than parent_chunk_size.";
      }
      return null;
    case "semantic":
      if (config.breakpoint_threshold < 0.1 || config.breakpoint_threshold > 0.99) {
        return "breakpoint_threshold must be between 0.10 and 0.99.";
      }
      if (config.min_chunk_size < 16 || config.min_chunk_size > 4096) {
        return "min_chunk_size must be between 16 and 4096 tokens.";
      }
      if (
        config.max_chunk_size !== null &&
        config.max_chunk_size !== undefined &&
        (config.max_chunk_size < 64 ||
          config.max_chunk_size > 8192 ||
          config.min_chunk_size > config.max_chunk_size)
      ) {
        return "max_chunk_size must be between 64 and 8192 tokens and >= min_chunk_size.";
      }
      if (
        config.probe_window_threshold !== null &&
        config.probe_window_threshold !== undefined &&
        (config.probe_window_threshold < 0 || config.probe_window_threshold > 10000)
      ) {
        return "probe_window_threshold must be between 0 and 10000 sentences.";
      }
      if (
        config.probe_window_tokens !== null &&
        config.probe_window_tokens !== undefined &&
        (config.probe_window_tokens < 16 || config.probe_window_tokens > 512)
      ) {
        return "probe_window_tokens must be between 16 and 512 tokens.";
      }
      if (
        config.chunk_overlap !== null &&
        config.chunk_overlap !== undefined &&
        (config.chunk_overlap < 0 ||
          config.chunk_overlap > 4096 ||
          (config.max_chunk_size !== null &&
            config.max_chunk_size !== undefined &&
            config.chunk_overlap >= config.max_chunk_size))
      ) {
        return "chunk_overlap must be between 0 and 4096 and strictly less than max_chunk_size.";
      }
      return null;
    case "markdown":
      if (config.headers_to_split_on.length === 0) {
        return "Select at least one Markdown header level.";
      }
      if (config.max_chunk_size < 64 || config.max_chunk_size > 8192) {
        return "max_chunk_size must be between 64 and 8192 tokens.";
      }
      if (
        config.chunk_overlap !== null &&
        config.chunk_overlap !== undefined &&
        (config.chunk_overlap < 0 ||
          config.chunk_overlap > 4096 ||
          config.chunk_overlap >= config.max_chunk_size)
      ) {
        return "chunk_overlap must be between 0 and 4096 and strictly less than max_chunk_size.";
      }
      return null;
  }
}

export function StrategyForm({
  initialConfig,
  initialName = "",
  submitLabel,
  submitting,
  hasCleanedText = false,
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
  }));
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
    setConfig({
      ...initialConfig,
      embedding_provider: initialConfig.embedding_provider ?? "gemini",
      strip_headers_footers: hasCleanedText ? (initialConfig.strip_headers_footers ?? false) : false,
      normalize_dot_leaders: initialConfig.normalize_dot_leaders ?? false,
      table_format: initialConfig.table_format ?? "markdown",
    });
    if (initialConfig.strategy === "recursive") {
      setSeparatorsText(JSON.stringify(initialConfig.separators));
    } else {
      setSeparatorsText(JSON.stringify(DEFAULT_RECURSIVE_SEPARATORS));
    }
    setSeparatorsError(null);
    setError(null);
  }, [hasCleanedText, initialConfig, initialName]);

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
    };
    setConfig(nextConfig);
    setStrategyName(preset.name.slice(0, 120));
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
    });
    setError(null);
  }

  const selectedEmbeddingProvider: EmbeddingProvider = config.embedding_provider ?? "gemini";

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
          className="mb-1 block text-xs font-medium text-slate-400"
        >
          Strategy Name <span className="text-slate-500">(optional)</span>
        </label>
        <input
          id="strategy-name-input"
          type="text"
          maxLength={120}
          value={strategyName}
          onChange={(event) => setStrategyName(event.target.value)}
          placeholder="Optional custom name (defaults to strategy type)"
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
        />
      </div>

      <div>
        <label
          htmlFor="strategy-select"
          className="mb-1 block text-xs font-medium text-slate-400"
        >
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="How your document is broken into smaller passages so the AI can search and reference it."
          >
            <span className="cursor-help transition-colors hover:text-slate-200">
              Chunking Strategy
            </span>
          </Tooltip>
        </label>
        <div className="relative">
          <select
            id="strategy-select"
            value={config.strategy}
            onChange={(event) => handleStrategyChange(event.target.value as ChunkingStrategy)}
            className="w-full appearance-none rounded-lg border border-slate-700 bg-slate-950 py-2 pl-2.5 pr-8 text-sm text-slate-100 focus:border-cyan-500 focus:outline-none"
          >
            <option value="recursive">Recursive (Token-Bounded)</option>
            <option value="parent_child">Parent-Child Hydration</option>
            <option value="markdown">Markdown Header Hierarchy</option>
            <option value="semantic">Semantic Breakpoints</option>
          </select>
          <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
        </div>
      </div>

      {config.strategy === "recursive" && (
        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Max size of each passage. Larger passages keep more context; smaller ones zero in on specific details."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Chunk Size (tokens)
              </span>
            </Tooltip>
            <input
              type="number"
              min={32}
              max={8192}
              value={config.chunk_size}
              onChange={(event) =>
                setConfig({ ...config, chunk_size: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Text repeated between neighboring passages so ideas aren't cut in half at a split."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Overlap (tokens)
              </span>
            </Tooltip>
            <input
              type="number"
              min={0}
              max={4096}
              value={config.chunk_overlap}
              onChange={(event) =>
                setConfig({ ...config, chunk_overlap: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>
        </div>
      )}

      {config.strategy === "parent_child" && (
        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="The larger surrounding passage sent to the AI once a smaller snippet inside it matches."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Parent Size
              </span>
            </Tooltip>
            <input
              type="number"
              min={64}
              max={16384}
              value={config.parent_chunk_size}
              onChange={(event) =>
                setConfig({ ...config, parent_chunk_size: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Text repeated between neighboring parent passages so ideas near a parent split aren't lost."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Parent Overlap
              </span>
            </Tooltip>
            <input
              type="number"
              min={0}
              max={4096}
              value={config.parent_overlap ?? 0}
              onChange={(event) =>
                setConfig({ ...config, parent_overlap: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="The smaller snippet size searched to pinpoint exact matches in your document."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Child Size
              </span>
            </Tooltip>
            <input
              type="number"
              min={32}
              max={4096}
              value={config.child_chunk_size}
              onChange={(event) =>
                setConfig({ ...config, child_chunk_size: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Text shared between neighboring search snippets inside the same larger passage."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Child Overlap
              </span>
            </Tooltip>
            <input
              type="number"
              min={0}
              max={2048}
              value={config.child_overlap}
              onChange={(event) =>
                setConfig({ ...config, child_overlap: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>
        </div>
      )}

      {config.strategy === "semantic" && (
        <div className="grid grid-cols-1 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="How big a topic shift is needed to start a new passage (0.10–0.99). Higher values create fewer, larger passages."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Breakpoint
              </span>
            </Tooltip>
            <input
              type="number"
              step="0.01"
              min={0.1}
              max={0.99}
              value={config.breakpoint_threshold}
              onChange={(event) =>
                setConfig({ ...config, breakpoint_threshold: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Smallest allowed passage size. Shorter pieces are automatically merged with a neighbor."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Min Size
              </span>
            </Tooltip>
            <input
              type="number"
              min={16}
              max={4096}
              value={config.min_chunk_size}
              onChange={(event) =>
                setConfig({ ...config, min_chunk_size: Number(event.target.value) || 0 })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
            />
          </label>
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Optional upper size limit per passage. Leave blank for no limit."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Max Size
              </span>
            </Tooltip>
            <input
              type="number"
              min={64}
              max={8192}
              placeholder="No cap"
              value={config.max_chunk_size ?? ""}
              onChange={(event) => {
                const raw = event.target.value.trim();
                const nextMax = raw === "" ? null : Number(raw) || 0;
                setConfig({
                  ...config,
                  max_chunk_size: nextMax,
                  ...(nextMax === null ? { chunk_overlap: null } : {}),
                });
              }}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-600"
            />
          </label>
        </div>
      )}

      {config.strategy === "markdown" && (
        <div className="space-y-2.5">
          <div>
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              className="mb-1"
              content="Heading levels (# to ######) that start a new passage while keeping track of its section path."
            >
              <span className="cursor-help text-xs text-slate-400 transition-colors hover:text-slate-200">
                Split on Headers
              </span>
            </Tooltip>
            <div className="flex flex-wrap gap-1.5">
              {ATX_HEADER_OPTIONS.map((hdr) => {
                const active = config.headers_to_split_on.includes(hdr);
                return (
                  <button
                    key={hdr}
                    type="button"
                    onClick={() => {
                      const next = active
                        ? config.headers_to_split_on.filter((item) => item !== hdr)
                        : [...config.headers_to_split_on, hdr];
                      setConfig({ ...config, headers_to_split_on: next });
                    }}
                    className={`rounded-md border px-2.5 py-1 font-mono text-xs transition ${
                      active
                        ? "border-cyan-500/60 bg-cyan-500/20 text-cyan-200"
                        : "border-slate-700 bg-slate-950 text-slate-400 hover:border-slate-600"
                    }`}
                  >
                    {hdr}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-2 items-end gap-2">
            <label className="space-y-1 text-xs text-slate-400">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content="Maximum size for a section. Longer sections are automatically split into smaller overlapping parts."
              >
                <span className="cursor-help transition-colors hover:text-slate-200">
                  Max Chunk Size
                </span>
              </Tooltip>
              <input
                type="number"
                min={64}
                max={8192}
                value={config.max_chunk_size}
                onChange={(event) =>
                  setConfig({ ...config, max_chunk_size: Number(event.target.value) || 0 })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100"
              />
            </label>
            <label className="inline-flex w-fit justify-self-start cursor-pointer select-none items-center gap-2 py-1.5 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={config.strip_headers}
                onChange={(event) => {
                  const checked = event.target.checked;
                  setConfig({
                    ...config,
                    strip_headers: checked,
                    ...(checked ? { repeat_section_header: false } : {}),
                  });
                }}
                className="rounded border-slate-600 bg-slate-900 text-cyan-500"
              />
              <Tooltip
                align="right"
                position="top"
                focusable={false}
                content="Hide heading lines from the passage text itself, while still showing which section it came from."
              >
                <span className="cursor-help transition-colors hover:text-white">
                  Strip headers
                </span>
              </Tooltip>
            </label>
          </div>
        </div>
      )}

      <div className="space-y-1 py-1">
        <label className="flex w-fit cursor-pointer select-none items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={config.contextual_prefix ?? false}
            onChange={(event) => setConfig({ ...config, contextual_prefix: event.target.checked })}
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
              setConfig({ ...config, strip_headers_footers: event.target.checked })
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
              setConfig({ ...config, normalize_dot_leaders: event.target.checked })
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
              setConfig({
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
      </div>

      {config.strategy !== "parent_child" && (
        <div className="space-y-2 rounded-lg border border-slate-800/80 bg-slate-950/50 px-2.5 py-2">
          <button
            type="button"
            aria-expanded={showAdvanced}
            onClick={() => setShowAdvanced((prev) => !prev)}
            className="flex w-full items-center justify-between text-left text-xs font-medium text-slate-400 transition hover:text-slate-200"
          >
            <span>Advanced Options</span>
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform ${showAdvanced ? "rotate-180" : ""}`}
            />
          </button>

          {showAdvanced && config.strategy === "recursive" && (
            <div className="space-y-1.5 pt-1">
              <div className="flex items-center justify-between gap-2">
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Ordered JSON array of separator strings used to split text hierarchically."
                >
                  <span className="cursor-help text-[11px] text-slate-400 transition-colors hover:text-slate-200">
                    Separators (JSON array)
                  </span>
                </Tooltip>
                <button
                  type="button"
                  onClick={() => {
                    const reset = [...DEFAULT_RECURSIVE_SEPARATORS];
                    setSeparatorsText(JSON.stringify(reset));
                    setSeparatorsError(null);
                    setConfig({ ...config, separators: reset });
                  }}
                  className="text-[11px] text-cyan-300 transition hover:text-cyan-200"
                >
                  Reset
                </button>
              </div>
              <input
                type="text"
                aria-label="Separators JSON array"
                value={separatorsText}
                onChange={(event) => {
                  const nextRaw = event.target.value;
                  setSeparatorsText(nextRaw);
                  const parsed = parseSeparatorsInput(nextRaw);
                  if (!parsed) {
                    setSeparatorsError(
                      "Enter a valid non-empty JSON array of strings, e.g. [\"\\n\\n\", \"\\n\", \" \", \"\"]."
                    );
                    return;
                  }
                  setSeparatorsError(null);
                  setConfig({ ...config, separators: parsed });
                }}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
              {separatorsError && (
                <p className="text-[11px] text-rose-300">{separatorsError}</p>
              )}
            </div>
          )}

          {showAdvanced && config.strategy === "markdown" && (
            <div className="space-y-2 pt-1">
              <label
                className={`flex w-fit select-none items-center gap-2 text-xs text-slate-300 ${
                  config.strip_headers ? "cursor-not-allowed opacity-50" : "cursor-pointer"
                }`}
              >
                <input
                  type="checkbox"
                  checked={config.repeat_section_header ?? false}
                  disabled={config.strip_headers}
                  onChange={(event) =>
                    setConfig({ ...config, repeat_section_header: event.target.checked })
                  }
                  className="rounded border-slate-600 bg-slate-900 text-cyan-500 disabled:opacity-50"
                />
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Prepend [section_path] to continuation sub-chunks when an oversized section is split (requires Strip headers OFF)."
                >
                  <span className="cursor-help transition-colors hover:text-white">
                    Repeat Section Header
                  </span>
                </Tooltip>
              </label>

              <label className="block space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Sub-split token overlap when a section exceeds Max Chunk Size. Leave blank for auto (min(64, max/8)); enter 0 for zero overlap."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">
                    Sub-split Overlap (tokens)
                  </span>
                </Tooltip>
                <input
                  type="number"
                  min={0}
                  max={4096}
                  placeholder="Auto (min(64, max/8))"
                  value={config.chunk_overlap ?? ""}
                  onChange={(event) => {
                    const raw = event.target.value.trim();
                    setConfig({
                      ...config,
                      chunk_overlap: raw === "" ? null : Number(raw),
                    });
                  }}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-600"
                />
              </label>
            </div>
          )}

          {showAdvanced && config.strategy === "semantic" && (
            <div className="grid grid-cols-1 gap-2 pt-1">
              <label className="space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Sentence count above which probe windows coalesce sentences. Blank = default (80); 0 = embed every sentence."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">
                    Probe Threshold
                  </span>
                </Tooltip>
                <input
                  type="number"
                  min={0}
                  max={10000}
                  placeholder="Default (80)"
                  value={config.probe_window_threshold ?? ""}
                  onChange={(event) => {
                    const raw = event.target.value.trim();
                    setConfig({
                      ...config,
                      probe_window_threshold: raw === "" ? null : Number(raw),
                    });
                  }}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-600"
                />
              </label>

              <label className="space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Target token size per coalesced probe window (16–512). Blank = auto."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">
                    Probe Tokens
                  </span>
                </Tooltip>
                <input
                  type="number"
                  min={16}
                  max={512}
                  placeholder="Auto (48–96)"
                  value={config.probe_window_tokens ?? ""}
                  onChange={(event) => {
                    const raw = event.target.value.trim();
                    setConfig({
                      ...config,
                      probe_window_tokens: raw === "" ? null : Number(raw),
                    });
                  }}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-600"
                />
              </label>

              <label className="space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Token overlap when an oversized semantic chunk is split by Max Size. Blank = auto; 0 = none."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">
                    Split Overlap
                  </span>
                </Tooltip>
                <input
                  type="number"
                  min={0}
                  max={4096}
                  placeholder={config.max_chunk_size == null ? "Needs Max" : "Auto"}
                  disabled={config.max_chunk_size == null}
                  value={config.chunk_overlap ?? ""}
                  onChange={(event) => {
                    const raw = event.target.value.trim();
                    setConfig({
                      ...config,
                      chunk_overlap: raw === "" ? null : Number(raw),
                    });
                  }}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 placeholder:text-slate-600 disabled:cursor-not-allowed disabled:opacity-50"
                />
              </label>
            </div>
          )}
        </div>
      )}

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
                activeCls:
                  "border-cyan-500/60 bg-cyan-500/15 text-cyan-100 ring-1 ring-cyan-500/30",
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
            const isSelected = selectedEmbeddingProvider === option.id;
            return (
              <button
                key={option.id}
                type="button"
                role="radio"
                aria-checked={isSelected}
                disabled={!option.available}
                onClick={() => setConfig({ ...config, embedding_provider: option.id })}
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

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-2.5 py-1.5 text-sm text-rose-200"
        >
          {error}
        </div>
      )}

      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-cyan-500 px-3 py-2 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-60"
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
            onClick={onCancel}
            className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:bg-slate-800"
          >
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
