import { Check, ChevronDown } from "lucide-react";
import { useId, type SelectHTMLAttributes } from "react";
import type { ChunkingConfig, IndexJobStatus, SidePipelineConfig } from "../../../api/types";
import { formatStrategyType, getIndexDisplayName } from "../../../utils/format";
import {
  DEFAULT_SIDE_PIPELINE_CONFIG,
  formatChunkingAdvancedTags,
} from "../../../utils/pipelineConfig";
import { Tooltip } from "../../ui/Tooltip";

export function formatCompactStrategyParams(config: ChunkingConfig): string {
  const suffix = [
    ...formatChunkingAdvancedTags(config),
    ...(config.contextual_prefix ? ["+prefix"] : []),
  ]
    .map((tag) => ` ${tag}`)
    .join("");
  switch (config.strategy) {
    case "recursive":
      return `${config.chunk_size}/${config.chunk_overlap}${suffix}`;
    case "parent_child":
      return `${config.parent_chunk_size}/${config.child_chunk_size}${suffix}`;
    case "semantic":
      return `t=${config.breakpoint_threshold}${config.max_chunk_size ? ` max=${config.max_chunk_size}` : ""}${suffix}`;
    case "markdown":
      return `max=${config.max_chunk_size}${suffix}`;
  }
}

export function formatIndexOption(idx: IndexJobStatus, showParams: boolean): string {
  const name = getIndexDisplayName(idx);
  const customTypeSuffix = idx.name?.trim() ? ` [${formatStrategyType(idx.strategy)}]` : "";
  const providerTag = idx.config.embedding_provider === "openrouter" ? " · OpenRouter" : "";
  if (showParams) {
    return `${name}${customTypeSuffix}${providerTag} (${formatCompactStrategyParams(idx.config)} · ${idx.total_chunks} chunks)`;
  }
  return `${name}${customTypeSuffix}${providerTag} · ${idx.total_chunks} chunks`;
}

export function StyledSelect({
  focusCls,
  diffCls = "",
  className = "",
  children,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement> & { focusCls: string; diffCls?: string }) {
  const borderCls = diffCls || "border-[var(--border-subtle)]";
  return (
    <div className="relative">
      <select
        {...props}
        className={`h-8 w-full appearance-none rounded-lg border bg-[var(--bg-pane)] pl-2.5 pr-7 text-xs text-[var(--text-primary)] focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${borderCls} ${focusCls} ${className}`}
      >
        {children}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
    </div>
  );
}

export function CheckboxRow({
  label,
  tooltip,
  tooltipAlign = "left",
  value,
  ariaLabel,
  disabled,
  accent,
  highlighted = false,
  onChange,
}: {
  label: string;
  tooltip: string;
  tooltipAlign?: "left" | "center" | "right";
  value: boolean;
  ariaLabel: string;
  disabled?: boolean;
  accent: "cyan" | "indigo";
  highlighted?: boolean;
  onChange: (next: boolean) => void;
}) {
  const checkboxId = useId();
  const checkedCls = disabled
    ? "border-[var(--border-strong)] bg-[var(--bg-hover)] text-[var(--text-muted)]"
    : accent === "cyan"
      ? "border-[var(--side-a)] bg-[var(--side-a)] text-[var(--bg-pane)]"
      : "border-[var(--side-b)] bg-[var(--side-b)] text-[var(--bg-pane)]";
  const uncheckedCls = disabled
    ? "border-[var(--border-subtle)] bg-[var(--bg-surface)]"
    : "border-[var(--border-strong)] bg-[var(--bg-pane)] group-hover:border-[var(--text-muted)]";
  const ringCls =
    accent === "cyan"
      ? "peer-focus-visible:ring-[var(--side-a)]"
      : "peer-focus-visible:ring-[var(--side-b)]";
  const highlightCls = highlighted
    ? accent === "cyan"
      ? "rounded-lg bg-[var(--side-a-soft)] px-1.5 -mx-1.5 ring-1 ring-[var(--side-a)]"
      : "rounded-lg bg-[var(--side-b-soft)] px-1.5 -mx-1.5 ring-1 ring-[var(--side-b)]"
    : "";

  return (
    <label
      htmlFor={checkboxId}
      className={`group inline-flex h-8 w-fit select-none items-center justify-self-start gap-2 ${highlightCls} ${
        disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer"
      }`}
    >
      <input
        id={checkboxId}
        type="checkbox"
        checked={value}
        disabled={disabled}
        aria-label={ariaLabel}
        onChange={(event) => onChange(event.target.checked)}
        className="peer sr-only"
      />
      <span
        aria-hidden="true"
        className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors peer-focus-visible:ring-2 ${ringCls} ${
          value ? checkedCls : uncheckedCls
        }`}
      >
        {value && <Check className="h-3 w-3" strokeWidth={3} />}
      </span>
      <Tooltip align={tooltipAlign} position="top" focusable={false} content={tooltip}>
        <span className="text-xs text-[var(--text-secondary)] transition-colors group-hover:text-[var(--text-primary)]">
          {label}
        </span>
      </Tooltip>
    </label>
  );
}

export function diffRingClass(changed: boolean, accent: "cyan" | "indigo"): string {
  if (!changed) {
    return "";
  }
  return accent === "cyan"
    ? "border-[var(--side-a)] ring-1 ring-[var(--side-a-soft)]"
    : "border-[var(--side-b)] ring-1 ring-[var(--side-b-soft)]";
}

export function countAdvancedOverrides(cfg: SidePipelineConfig, isParentChild: boolean): number {
  let count = 0;
  if (cfg.rrf_k !== DEFAULT_SIDE_PIPELINE_CONFIG.rrf_k) count += 1;
  if (cfg.dense_weight !== DEFAULT_SIDE_PIPELINE_CONFIG.dense_weight) count += 1;
  if (cfg.sparse_weight !== DEFAULT_SIDE_PIPELINE_CONFIG.sparse_weight) count += 1;
  if (cfg.candidate_multiplier !== DEFAULT_SIDE_PIPELINE_CONFIG.candidate_multiplier) count += 1;
  if (cfg.min_candidates !== DEFAULT_SIDE_PIPELINE_CONFIG.min_candidates) count += 1;
  if ((cfg.rerank_pool_size ?? null) !== null) count += 1;
  if (cfg.fts_mode !== DEFAULT_SIDE_PIPELINE_CONFIG.fts_mode) count += 1;
  if (cfg.fts_length_norm !== DEFAULT_SIDE_PIPELINE_CONFIG.fts_length_norm) count += 1;
  if (isParentChild && (cfg.parent_score_aggregation ?? "max") !== "max") count += 1;
  return count;
}

export function getSidePanelClasses(accent: "cyan" | "indigo", hasSideLabel: boolean) {
  const isSideB = accent === "indigo";
  const borderCls = hasSideLabel
    ? isSideB
      ? "border-[var(--border-subtle)]"
      : "border-[var(--border-subtle)]"
    : "border-[var(--border-subtle)]";
  const focusCls = isSideB ? "focus:border-[var(--side-b)]" : "focus:border-[var(--side-a)]";
  const badgeCls = isSideB
    ? "bg-[var(--side-b-soft)] text-[var(--side-b)]"
    : "bg-[var(--side-a-soft)] text-[var(--side-a)]";
  const headerRuleCls = "bg-[var(--border-subtle)]";
  const inputCls = `h-8 w-full rounded-lg border bg-[var(--bg-pane)] px-2.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${focusCls}`;
  const sectionCardCls = `rounded-xl border bg-[var(--bg-surface)] p-2.5 ${borderCls}`;
  return { focusCls, badgeCls, headerRuleCls, inputCls, sectionCardCls };
}
