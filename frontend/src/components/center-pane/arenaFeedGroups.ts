import type { ArenaMode, ArenaRunRead, ModelCatalogItem } from "../../api/types";
import { formatStrategyType } from "../../utils/format";
import { describeActiveCustomizations } from "../../utils/pipelineConfig";
import { resolveModelDisplay } from "./ModelSelect";

const TIME_GAP_THRESHOLD_MS = 30 * 60 * 1000;

export type DividerReason = "first" | "setup_change" | "time_gap" | null;

export interface ArenaSetupSummary {
  signature: string;
  mode: ArenaMode;
  modeLabel: string;
  comparisonLabel: string;
  diffPills: string[];
  timestampLabel: string;
}

export interface ArenaBatchStats {
  winsA: number;
  winsB: number;
  ties: number;
  errors: number;
  judged: number;
  totalCostUsd: number;
  expectedSize: number;
  isStreaming: boolean;
}

export interface ArenaFeedRunItem {
  run: ArenaRunRead;
  runNumber: number;
  isStreaming: boolean;
}

export type ArenaFeedEntry =
  | {
      kind: "single";
      key: string;
      run: ArenaRunRead;
      runNumber: number;
      isStreaming: boolean;
      setup: ArenaSetupSummary;
      showDivider: boolean;
      dividerReason: DividerReason;
    }
  | {
      kind: "batch";
      key: string;
      batchId: string;
      runs: ArenaFeedRunItem[];
      stats: ArenaBatchStats;
      setup: ArenaSetupSummary;
      showDivider: boolean;
      dividerReason: DividerReason;
    };

function formatModeLabel(mode: ArenaMode): string {
  switch (mode) {
    case "model_comparison":
      return "Model A vs B";
    case "strategy_comparison":
      return "Strategy A vs B";
    case "ablation":
      return "Pipeline Ablation";
  }
}

function isSameCalendarDay(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

export function formatRunGroupTimestamp(isoString: string, now: Date = new Date()): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const timePart = date.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
  if (isSameCalendarDay(date, now)) {
    return `Today, ${timePart}`;
  }
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (isSameCalendarDay(date, yesterday)) {
    return `Yesterday, ${timePart}`;
  }
  const datePart = date.toLocaleDateString([], {
    month: "short",
    day: "numeric",
  });
  return `${datePart}, ${timePart}`;
}

function buildSetupSummary(
  run: ArenaRunRead,
  models: ModelCatalogItem[],
  indexNameById: ReadonlyMap<string, string> | undefined,
  now: Date
): ArenaSetupSummary {
  const displayA = resolveModelDisplay(run.model_a, models).label;
  const displayB = resolveModelDisplay(run.model_b, models).label;
  const strategyA =
    indexNameById?.get(run.index_a_id) ??
    formatStrategyType(run.retrieval_a.telemetry.strategy || "index-a");
  const strategyB =
    (run.index_b_id ? indexNameById?.get(run.index_b_id) : undefined) ??
    (run.retrieval_b
      ? formatStrategyType(run.retrieval_b.telemetry.strategy || "index-b")
      : strategyA);

  const comparisonLabel =
    run.mode === "model_comparison"
      ? `${displayA} vs ${displayB}`
      : run.mode === "strategy_comparison"
        ? `${strategyA} vs ${strategyB}`
        : `${displayA} · ${strategyA}`;

  const diffPills = describeActiveCustomizations(run.config_a, run.config_b);
  const signature = JSON.stringify([
    run.mode,
    run.index_a_id,
    run.index_b_id ?? null,
    run.model_a,
    run.model_b,
    diffPills,
  ]);

  return {
    signature,
    mode: run.mode,
    modeLabel: formatModeLabel(run.mode),
    comparisonLabel,
    diffPills,
    timestampLabel: formatRunGroupTimestamp(run.created_at, now),
  };
}

function computeBatchStats(items: ArenaFeedRunItem[]): ArenaBatchStats {
  let winsA = 0;
  let winsB = 0;
  let ties = 0;
  let errors = 0;
  let judged = 0;
  let totalCostUsd = 0;
  let expectedSize = items.length;
  let isStreaming = false;

  for (const item of items) {
    const { run } = item;
    if (item.isStreaming) {
      isStreaming = true;
    }
    if (run.batch_size && run.batch_size > expectedSize) {
      expectedSize = run.batch_size;
    }
    if (run.metrics_a.error || run.metrics_b.error) {
      errors += 1;
    }
    if (run.eval_result) {
      judged += 1;
      if (run.eval_result.winner === "a") {
        winsA += 1;
      } else if (run.eval_result.winner === "b") {
        winsB += 1;
      } else {
        ties += 1;
      }
    }
    const rerankCostA = run.retrieval_a.telemetry.rerank_cost_usd ?? 0;
    const rerankCostB = run.retrieval_b?.telemetry.rerank_cost_usd ?? 0;
    totalCostUsd +=
      (run.metrics_a.cost_usd || 0) +
      (run.metrics_b.cost_usd || 0) +
      rerankCostA +
      rerankCostB;
  }

  return {
    winsA,
    winsB,
    ties,
    errors,
    judged,
    totalCostUsd,
    expectedSize,
    isStreaming,
  };
}

function resolveDividerReason(
  previousSignature: string | null,
  previousTimeMs: number | null,
  currentSignature: string,
  currentIso: string
): DividerReason {
  if (previousSignature === null || previousTimeMs === null) {
    return "first";
  }
  if (previousSignature !== currentSignature) {
    return "setup_change";
  }
  const currentTimeMs = new Date(currentIso).getTime();
  if (!Number.isNaN(currentTimeMs) && !Number.isNaN(previousTimeMs)) {
    const prevDate = new Date(previousTimeMs);
    const currDate = new Date(currentTimeMs);
    if (
      !isSameCalendarDay(prevDate, currDate) ||
      Math.abs(currentTimeMs - previousTimeMs) > TIME_GAP_THRESHOLD_MS
    ) {
      return "time_gap";
    }
  }
  return null;
}

export function buildArenaFeedEntries(
  runs: ArenaRunRead[],
  activeRun: ArenaRunRead | null,
  models: ModelCatalogItem[],
  indexNameById?: ReadonlyMap<string, string>,
  now: Date = new Date()
): ArenaFeedEntry[] {
  const combined: ArenaFeedRunItem[] = runs.map((run, idx) => ({
    run,
    runNumber: idx + 1,
    isStreaming: false,
  }));

  if (activeRun && !runs.some((r) => r.id === activeRun.id)) {
    combined.push({
      run: activeRun,
      runNumber: combined.length + 1,
      isStreaming: true,
    });
  }

  const entries: ArenaFeedEntry[] = [];
  let previousSignature: string | null = null;
  let previousTimeMs: number | null = null;

  let i = 0;
  while (i < combined.length) {
    const current = combined[i];
    const batchId = current.run.batch_id?.trim() || null;

    if (batchId) {
      const group: ArenaFeedRunItem[] = [current];
      let j = i + 1;
      while (j < combined.length && (combined[j].run.batch_id?.trim() || null) === batchId) {
        group.push(combined[j]);
        j += 1;
      }

      const setup = buildSetupSummary(current.run, models, indexNameById, now);
      const dividerReason = resolveDividerReason(
        previousSignature,
        previousTimeMs,
        setup.signature,
        current.run.created_at
      );
      entries.push({
        kind: "batch",
        key: `batch-${batchId}-${current.run.id}`,
        batchId,
        runs: group,
        stats: computeBatchStats(group),
        setup,
        showDivider: dividerReason !== null,
        dividerReason,
      });

      const lastItem = group[group.length - 1];
      previousSignature = setup.signature;
      previousTimeMs = new Date(lastItem.run.created_at).getTime();
      i = j;
      continue;
    }

    const setup = buildSetupSummary(current.run, models, indexNameById, now);
    const dividerReason = resolveDividerReason(
      previousSignature,
      previousTimeMs,
      setup.signature,
      current.run.created_at
    );
    entries.push({
      kind: "single",
      key: `single-${current.run.id}`,
      run: current.run,
      runNumber: current.runNumber,
      isStreaming: current.isStreaming,
      setup,
      showDivider: dividerReason !== null,
      dividerReason,
    });

    previousSignature = setup.signature;
    previousTimeMs = new Date(current.run.created_at).getTime();
    i += 1;
  }

  return entries;
}
