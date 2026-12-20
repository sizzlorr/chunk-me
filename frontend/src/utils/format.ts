import type { IndexJobStatus } from "../api/types";

/** Format elapsed milliseconds concisely (`850ms` under 1s, `15.2s` at 1s+). */
export function formatDurationMs(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) {
    return "0ms";
  }
  if (ms < 1000) {
    return `${Math.round(ms)}ms`;
  }
  return `${(ms / 1000).toFixed(1)}s`;
}

/** Format a chunking strategy identifier for display (e.g. `parent_child` -> `parent-child`). */
export function formatStrategyType(strategy: string): string {
  return strategy.replace(/_/g, "-");
}

/** Return the custom strategy name when set, otherwise the formatted chunking strategy type. */
export function getIndexDisplayName(
  index: Pick<IndexJobStatus, "name" | "strategy"> | null | undefined,
  fallback = "Chunking Strategy"
): string {
  if (!index) {
    return fallback;
  }
  const custom = index.name?.trim();
  if (custom) {
    return custom;
  }
  return formatStrategyType(index.strategy);
}
