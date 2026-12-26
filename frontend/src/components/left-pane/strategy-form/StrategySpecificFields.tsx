import { ChevronDown } from "lucide-react";
import type { ChunkingConfig } from "../../../api/types";
import { Tooltip } from "../../ui/Tooltip";
import {
  ATX_HEADER_OPTIONS,
  DEFAULT_RECURSIVE_SEPARATORS,
  parseSeparatorsInput,
} from "./validation";

interface StrategySpecificFieldsProps {
  config: ChunkingConfig;
  onChange: (next: ChunkingConfig) => void;
}

const INPUT_CLASS =
  "w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1.5 font-mono text-sm tabular-nums text-[var(--text-primary)] placeholder:font-sans placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none disabled:cursor-not-allowed disabled:opacity-50";

export function StrategySpecificFields({ config, onChange }: StrategySpecificFieldsProps) {
  if (config.strategy === "recursive") {
    return (
      <div className="grid grid-cols-2 gap-2">
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="Max size of each passage. Larger passages keep more context; smaller ones zero in on specific details."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Chunk size (tokens)
            </span>
          </Tooltip>
          <input
            type="number"
            min={32}
            max={8192}
            value={config.chunk_size}
            onChange={(event) =>
              onChange({ ...config, chunk_size: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content="Text repeated between neighboring passages so ideas aren't cut in half at a split."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Overlap (tokens)
            </span>
          </Tooltip>
          <input
            type="number"
            min={0}
            max={4096}
            value={config.chunk_overlap}
            onChange={(event) =>
              onChange({ ...config, chunk_overlap: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
      </div>
    );
  }

  if (config.strategy === "parent_child") {
    return (
      <div className="grid grid-cols-2 gap-2">
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="The larger surrounding passage sent to the AI once a smaller snippet inside it matches."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Parent size
            </span>
          </Tooltip>
          <input
            type="number"
            min={64}
            max={16384}
            value={config.parent_chunk_size}
            onChange={(event) =>
              onChange({ ...config, parent_chunk_size: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content="Text repeated between neighboring parent passages so ideas near a parent split aren't lost."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Parent overlap
            </span>
          </Tooltip>
          <input
            type="number"
            min={0}
            max={4096}
            value={config.parent_overlap ?? 0}
            onChange={(event) =>
              onChange({ ...config, parent_overlap: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="The smaller snippet size searched to pinpoint exact matches in your document."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Child size
            </span>
          </Tooltip>
          <input
            type="number"
            min={32}
            max={4096}
            value={config.child_chunk_size}
            onChange={(event) =>
              onChange({ ...config, child_chunk_size: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content="Text shared between neighboring search snippets inside the same larger passage."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Child overlap
            </span>
          </Tooltip>
          <input
            type="number"
            min={0}
            max={2048}
            value={config.child_overlap}
            onChange={(event) =>
              onChange({ ...config, child_overlap: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
      </div>
    );
  }

  if (config.strategy === "semantic") {
    return (
      <div className="grid grid-cols-1 gap-2">
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="How big a topic shift is needed to start a new passage (0.10–0.99). Higher values create fewer, larger passages."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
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
              onChange({ ...config, breakpoint_threshold: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="Smallest allowed passage size. Shorter pieces are automatically merged with a neighbor."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Min size
            </span>
          </Tooltip>
          <input
            type="number"
            min={16}
            max={4096}
            value={config.min_chunk_size}
            onChange={(event) =>
              onChange({ ...config, min_chunk_size: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="Optional upper size limit per passage. Leave blank for no limit."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Max size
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
              onChange({
                ...config,
                max_chunk_size: nextMax,
                ...(nextMax === null ? { chunk_overlap: null } : {}),
              });
            }}
            className={INPUT_CLASS}
          />
        </label>
      </div>
    );
  }

  return (
    <div className="space-y-2.5">
      <div>
        <Tooltip
          align="left"
          position="top"
          focusable={false}
          className="mb-1"
          content="Heading levels (# to ######) that start a new passage while keeping track of its section path."
        >
          <span className="cursor-help text-xs text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]">
            Split on headers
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
                  onChange({ ...config, headers_to_split_on: next });
                }}
                className={`cursor-pointer rounded-lg border px-2.5 py-1 font-mono text-xs transition ${
                  active
                    ? "border-[var(--accent-primary)] bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-pane)] text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                }`}
              >
                {hdr}
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid grid-cols-2 items-end gap-2">
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="Maximum size for a section. Longer sections are automatically split into smaller overlapping parts."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Max chunk size
            </span>
          </Tooltip>
          <input
            type="number"
            min={64}
            max={8192}
            value={config.max_chunk_size}
            onChange={(event) =>
              onChange({ ...config, max_chunk_size: Number(event.target.value) || 0 })
            }
            className={INPUT_CLASS}
          />
        </label>
        <label className="inline-flex w-fit cursor-pointer select-none items-center gap-2 justify-self-start py-1.5 text-xs text-[var(--text-secondary)]">
          <input
            type="checkbox"
            checked={config.strip_headers}
            onChange={(event) => {
              const checked = event.target.checked;
              onChange({
                ...config,
                strip_headers: checked,
                ...(checked ? { repeat_section_header: false } : {}),
              });
            }}
            className="rounded accent-[var(--accent-primary)]"
          />
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content="Hide heading lines from the passage text itself, while still showing which section it came from."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Strip headers
            </span>
          </Tooltip>
        </label>
      </div>
    </div>
  );
}

interface StrategyAdvancedFieldsProps {
  config: ChunkingConfig;
  showAdvanced: boolean;
  onToggleAdvanced: () => void;
  separatorsText: string;
  separatorsError: string | null;
  onSeparatorsTextChange: (next: string) => void;
  onSeparatorsErrorChange: (err: string | null) => void;
  onChange: (next: ChunkingConfig) => void;
}

export function StrategyAdvancedFields({
  config,
  showAdvanced,
  onToggleAdvanced,
  separatorsText,
  separatorsError,
  onSeparatorsTextChange,
  onSeparatorsErrorChange,
  onChange,
}: StrategyAdvancedFieldsProps) {
  if (config.strategy === "parent_child") {
    return null;
  }

  return (
    <div className="space-y-2 rounded-xl bg-[var(--bg-surface-elevated)] px-2.5 py-2">
      <button
        type="button"
        aria-expanded={showAdvanced}
        onClick={onToggleAdvanced}
        className="flex w-full cursor-pointer items-center justify-between text-left text-xs font-medium text-[var(--text-secondary)] transition hover:text-[var(--text-primary)]"
      >
        <span>Advanced options</span>
        <ChevronDown
          className={`h-3.5 w-3.5 text-[var(--text-muted)] transition-transform ${
            showAdvanced ? "rotate-180" : ""
          }`}
        />
      </button>

      {showAdvanced && config.strategy === "recursive" && (
        <div className="space-y-1.5 border-t border-[var(--border-subtle)] pt-2">
          <div className="flex items-center justify-between gap-2">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Ordered JSON array of separator strings used to split text hierarchically."
            >
              <span className="cursor-help text-[11px] text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]">
                Separators (JSON array)
              </span>
            </Tooltip>
            <button
              type="button"
              onClick={() => {
                const reset = [...DEFAULT_RECURSIVE_SEPARATORS];
                onSeparatorsTextChange(JSON.stringify(reset));
                onSeparatorsErrorChange(null);
                onChange({ ...config, separators: reset });
              }}
              className="cursor-pointer text-[11px] font-medium text-[var(--accent-primary)] transition hover:opacity-80"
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
              onSeparatorsTextChange(nextRaw);
              const parsed = parseSeparatorsInput(nextRaw);
              if (!parsed) {
                onSeparatorsErrorChange(
                  'Enter a valid non-empty JSON array of strings, e.g. ["\\n\\n", "\\n", " ", ""].'
                );
                return;
              }
              onSeparatorsErrorChange(null);
              onChange({ ...config, separators: parsed });
            }}
            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1.5 font-mono text-xs text-[var(--text-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
          />
          {separatorsError && (
            <p className="text-[11px] text-[var(--status-danger)]">{separatorsError}</p>
          )}
        </div>
      )}

      {showAdvanced && config.strategy === "markdown" && (
        <div className="space-y-2 border-t border-[var(--border-subtle)] pt-2">
          <label
            className={`flex w-fit select-none items-center gap-2 text-xs text-[var(--text-secondary)] ${
              config.strip_headers ? "cursor-not-allowed opacity-50" : "cursor-pointer"
            }`}
          >
            <input
              type="checkbox"
              checked={config.repeat_section_header ?? false}
              disabled={config.strip_headers}
              onChange={(event) =>
                onChange({ ...config, repeat_section_header: event.target.checked })
              }
              className="rounded accent-[var(--accent-primary)] disabled:opacity-50"
            />
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Prepend [section_path] to continuation sub-chunks when an oversized section is split (requires Strip headers OFF)."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Repeat section header
              </span>
            </Tooltip>
          </label>

          <label className="block space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Sub-split token overlap when a section exceeds Max Chunk Size. Leave blank for auto (min(64, max/8)); enter 0 for zero overlap."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Sub-split overlap (tokens)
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
                onChange({
                  ...config,
                  chunk_overlap: raw === "" ? null : Number(raw),
                });
              }}
              className={INPUT_CLASS}
            />
          </label>
        </div>
      )}

      {showAdvanced && config.strategy === "semantic" && (
        <div className="grid grid-cols-1 gap-2 border-t border-[var(--border-subtle)] pt-2">
          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Sentence count above which probe windows coalesce sentences. Blank = default (80); 0 = embed every sentence."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Probe threshold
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
                onChange({
                  ...config,
                  probe_window_threshold: raw === "" ? null : Number(raw),
                });
              }}
              className={INPUT_CLASS}
            />
          </label>

          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Target token size per coalesced probe window (16–512). Blank = auto."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Probe tokens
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
                onChange({
                  ...config,
                  probe_window_tokens: raw === "" ? null : Number(raw),
                });
              }}
              className={INPUT_CLASS}
            />
          </label>

          <label className="space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Token overlap when an oversized semantic chunk is split by Max Size. Blank = auto; 0 = none."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Split overlap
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
                onChange({
                  ...config,
                  chunk_overlap: raw === "" ? null : Number(raw),
                });
              }}
              className={INPUT_CLASS}
            />
          </label>
        </div>
      )}
    </div>
  );
}
