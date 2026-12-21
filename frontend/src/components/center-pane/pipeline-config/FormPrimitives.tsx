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
  const borderCls = diffCls || "border-slate-800";
  return (
    <div className="relative">
      <select
        {...props}
        className={`h-8 w-full appearance-none rounded-lg border bg-slate-900 pl-2.5 pr-7 text-xs text-slate-100 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${borderCls} ${focusCls} ${className}`}
      >
        {children}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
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
    ? "border-slate-600 bg-slate-700 text-slate-300"
    : accent === "cyan"
      ? "border-cyan-400 bg-cyan-500 text-slate-950"
      : "border-indigo-400 bg-indigo-500 text-white";
  const uncheckedCls = disabled
    ? "border-slate-800 bg-slate-900"
    : "border-slate-700 bg-slate-900 group-hover:border-slate-500";
  const ringCls =
    accent === "cyan"
      ? "peer-focus-visible:ring-cyan-500/60"
      : "peer-focus-visible:ring-indigo-500/60";
  const highlightCls = highlighted
    ? accent === "cyan"
      ? "rounded-lg bg-cyan-500/10 px-1.5 -mx-1.5 ring-1 ring-cyan-500/45"
      : "rounded-lg bg-indigo-500/10 px-1.5 -mx-1.5 ring-1 ring-indigo-500/45"
    : "";

  return (
    <label
      htmlFor={checkboxId}
      className={`group inline-flex h-8 w-fit cursor-pointer select-none items-center justify-self-start gap-2 ${highlightCls} ${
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
        <span className="text-xs text-slate-300 transition-colors group-hover:text-slate-100">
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
    ? "border-cyan-500/55 ring-1 ring-cyan-500/35"
    : "border-indigo-500/55 ring-1 ring-indigo-500/35";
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
      ? "border-indigo-500/25"
      : "border-cyan-500/25"
    : "border-slate-800/80";
  const focusCls = isSideB ? "focus:border-indigo-500" : "focus:border-cyan-500";
  const badgeCls = isSideB
    ? "border-indigo-500/35 bg-indigo-500/15 text-indigo-200"
    : "border-cyan-500/35 bg-cyan-500/15 text-cyan-200";
  const headerRuleCls = isSideB ? "bg-indigo-500/25" : "bg-cyan-500/25";
  const inputCls = `h-8 w-full rounded-lg border bg-slate-900 px-2.5 text-xs text-slate-100 placeholder:text-slate-600 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${focusCls}`;
  const sectionCardCls = `rounded-xl border bg-slate-950/70 p-2.5 ${borderCls}`;
  return { focusCls, badgeCls, headerRuleCls, inputCls, sectionCardCls };
}
