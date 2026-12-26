import { Award, Scale, Timer } from "lucide-react";
import { formatDurationMs } from "../../utils/format";
import type { SuiteSummary } from "./parseResultsJson";

export function formatPct(value: number | null): string {
  return value === null ? "—" : `${(value * 100).toFixed(1)}%`;
}

interface ReportKpiStripProps {
  overallSummary: SuiteSummary;
  activeSuiteKey: string;
  suitesCount: number;
  distinctQueriesCount: number;
}

const KPI_CARD_CLS =
  "rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-4 [box-shadow:var(--shadow-pane)]";

export function ReportKpiStrip({
  overallSummary,
  activeSuiteKey,
  suitesCount,
  distinctQueriesCount,
}: ReportKpiStripProps) {
  return (
    <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
      <div className={KPI_CARD_CLS}>
        <div className="text-[13px] font-medium text-[var(--text-secondary)]">
          Evaluated runs
        </div>
        <div className="mt-1 font-mono text-2xl font-semibold text-[var(--text-primary)]">
          {overallSummary.runsCount}
        </div>
        <div className="mt-1 text-[11px] text-[var(--text-muted)]">
          {activeSuiteKey === "all"
            ? `${suitesCount} suites · ${distinctQueriesCount} queries`
            : overallSummary.suiteLabel}
        </div>
      </div>

      <div className={KPI_CARD_CLS}>
        <div className="flex items-center gap-1.5 text-[13px] font-medium text-[var(--text-secondary)]">
          <Award className="h-3.5 w-3.5 text-[var(--side-b)]" />
          <span>
            {overallSummary.abstentionCount > 0 ? "Answerable split" : "Verdict split"}
          </span>
        </div>
        <div className="mt-1.5 flex items-baseline gap-1.5 font-mono text-sm font-semibold">
          <span className="text-[var(--side-a)]">{overallSummary.winsA}A</span>
          <span className="text-[var(--text-muted)]">/</span>
          <span className="text-[var(--text-secondary)]">{overallSummary.ties}T</span>
          <span className="text-[var(--text-muted)]">/</span>
          <span className="text-[var(--side-b)]">{overallSummary.winsB}B</span>
        </div>
        <div className="mt-2 flex h-2 w-full overflow-hidden rounded-full bg-[var(--bg-surface-elevated)]">
          <div
            style={{
              width: `${(overallSummary.winsA / Math.max(1, overallSummary.answerableCount)) * 100}%`,
              backgroundColor: "var(--side-a)",
            }}
          />
          <div
            style={{
              width: `${(overallSummary.ties / Math.max(1, overallSummary.answerableCount)) * 100}%`,
              backgroundColor: "var(--chart-point-muted)",
            }}
          />
          <div
            style={{
              width: `${(overallSummary.winsB / Math.max(1, overallSummary.answerableCount)) * 100}%`,
              backgroundColor: "var(--side-b)",
            }}
          />
        </div>
        {overallSummary.abstentionCount > 0 && (
          <div className="mt-1.5 font-mono text-[11px] text-[var(--status-warning)]">
            Abstention Pass: A {overallSummary.abstentionPassA}/
            {overallSummary.abstentionCount} · B {overallSummary.abstentionPassB}/
            {overallSummary.abstentionCount}
          </div>
        )}
      </div>

      <div className={KPI_CARD_CLS}>
        <div className="flex items-center gap-1.5 text-[13px] font-medium text-[var(--text-secondary)]">
          <Scale className="h-3.5 w-3.5 text-[var(--side-a)]" />
          <span>
            {overallSummary.abstentionCount > 0 ? "Answerable relevancy" : "Mean relevancy"}
          </span>
        </div>
        <div className="mt-1 flex items-baseline gap-2 font-mono text-lg font-semibold">
          <span className="text-[var(--side-a)]">{formatPct(overallSummary.avgRelA)}</span>
          <span className="text-xs font-normal text-[var(--text-muted)]">vs</span>
          <span className="text-[var(--side-b)]">{formatPct(overallSummary.avgRelB)}</span>
        </div>
        <div className="mt-1 font-mono text-[11px] text-[var(--text-muted)]">
          Faith: {formatPct(overallSummary.avgFaithA)} / {formatPct(overallSummary.avgFaithB)}
        </div>
      </div>

      <div className={KPI_CARD_CLS}>
        <div className="flex items-center gap-1.5 text-[13px] font-medium text-[var(--text-secondary)]">
          <Timer className="h-3.5 w-3.5 text-[var(--status-success)]" />
          <span>Avg TTFT (A / B)</span>
        </div>
        <div className="mt-1 flex items-baseline gap-1.5 font-mono text-lg font-semibold">
          <span className="text-[var(--side-a)]">
            {overallSummary.avgTtftA ? formatDurationMs(overallSummary.avgTtftA) : "—"}
          </span>
          <span className="text-xs font-normal text-[var(--text-muted)]">/</span>
          <span className="text-[var(--side-b)]">
            {overallSummary.avgTtftB ? formatDurationMs(overallSummary.avgTtftB) : "—"}
          </span>
        </div>
        <div className="mt-1 font-mono text-[11px] text-[var(--text-muted)]">
          Total: {formatDurationMs(overallSummary.avgTotalMsA)} /{" "}
          {formatDurationMs(overallSummary.avgTotalMsB)}
        </div>
      </div>

      <div className={KPI_CARD_CLS}>
        <div className="text-[13px] font-medium text-[var(--text-secondary)]">
          Generation spend
        </div>
        <div className="mt-1 font-mono text-2xl font-semibold text-[var(--status-success)]">
          ${overallSummary.totalCostUsd.toFixed(4)}
        </div>
        <div className="mt-1 font-mono text-[11px] text-[var(--text-muted)]">
          Avg In: {Math.round(overallSummary.avgInputTokensA)}t /{" "}
          {Math.round(overallSummary.avgInputTokensB)}t
        </div>
      </div>
    </section>
  );
}
